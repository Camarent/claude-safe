"""A phased feature run by the backlog loop in one wake: the phases and the finish phase run in order and the batch lands; a cut driver resumes at the failed phase; a manual phase gives up with no retry; a later feature is held behind it."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import cli_feature, cli_plan, cli_wave
from pipeline import plan_files as pf
from pipeline.backlog_checks import loop_lock_refusal
from pipeline.backlog_state import LoopState
from pipeline.backlog_wake import wake
from pipeline.configuration import (
    BACKLOG_BATCH_PROMPT_FILE,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_PHASE_SYNCED,
    BACKLOG_PLAN_CMD_NAME,
    DONE,
    ENV_BACKLOG_BATCH,
    EV_REPORT,
    LANDING_STEPS,
    ORCH_LOG,
    PHASES_DIR,
    WORK_DIR,
)
from tests.backlog_test_fakes import FakeGit, FakePorts, _project, _settings, _store, _write_numbers
from tests.isolated import isolate_cwd
from tests.support.gitrepo import git

BRIEF_TEXT = "# Big job\n\nBuild the big thing in two phases.\n"
BUILD = "01-build"
CHECK = "02-check"
FINISH = "03-finish"
MANUAL = "MANUAL: open the dashboard"


def _write_landing(folder: Path) -> None:
    """The landing step of the driver in the orch log of the finish phase, as a real driver run writes it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ORCH_LOG).write_text(json.dumps({"ev": EV_REPORT, "task": LANDING_STEPS[0], "verdict": DONE}) + "\n", encoding="utf-8")


class _Ports(FakePorts):
    """The wake's outside world: the planner command writes the feature plan, the driver command runs the real cmd_feature of the batch."""

    def __init__(self, case: "PhasedFeatureTest") -> None:
        super().__init__(on_driver=case.run_driver)
        self.case = case

    def command(self, args, cwd, env, log_path) -> int:
        if BACKLOG_PLAN_CMD_NAME in args:
            self.commands.append(list(args))
            self.case.plan_feature()
            return self.plan_code
        return super().command(args, cwd, env, log_path)


class PhasedFeatureTest(unittest.TestCase):
    def setUp(self) -> None:
        isolate_cwd(self)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = _project(self.tmp)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "init")
        self.git = FakeGit()
        self.ports = _Ports(self)
        self.check_done_when = "true"
        self.cut_check_once = False
        self.stages: list[str] = []
        self.lock_held: list[bool] = []

    def _feature(self, problem: str, brief: str) -> str:
        path = self.repo / "briefs" / brief
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(BRIEF_TEXT, encoding="utf-8")
        return _store(self.repo).add_feature(problem, "the job is done", f"briefs/{brief}", self.repo).id

    def batch(self) -> str:
        state = LoopState(self.repo).load_batch()
        if state is None:
            raise AssertionError("no open batch")
        return state.batch

    def plan_feature(self) -> None:
        """The planner port: the feature plan of the open batch with two phases, and a TASKS.md per phase so no architect runs."""
        batch = self.batch()
        with redirect_stdout(StringIO()):
            cli_plan.main(["plan-init", "--feature", batch, "--goal", "g", "--dir", str(self.repo)])
            cli_plan.main(
                ["phase", "--feature", batch, "--name", "build", "--goal", "build", "--done-when", "true", "--paths", "src/build", "--dir", str(self.repo)]
            )
            cli_plan.main(
                [
                    "phase",
                    "--feature",
                    batch,
                    "--name",
                    "check",
                    "--goal",
                    "check",
                    "--done-when",
                    self.check_done_when,
                    "--paths",
                    "src/check",
                    "--depends",
                    "build",
                    "--dir",
                    str(self.repo),
                ]
            )
        for phase in (BUILD, CHECK):
            folder = self.repo / WORK_DIR / batch / PHASES_DIR / phase
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "TASKS.md").write_text("# Stage\n", encoding="utf-8")

    def run_driver(self, _cwd: Path) -> None:
        """The driver port: the real cmd_feature for the open batch, with the batch in the environment as the loop gives it."""
        batch = self.batch()
        self.lock_held.append(loop_lock_refusal(self.repo, None) is not None)  # the loop lock is held during the driver run
        # allow_dirty: the scratch project keeps its backlog notes and briefs untracked; the wake checks the checkout itself (FakeGit)
        args = argparse.Namespace(feature=batch, dir=str(self.repo), max_waves=12, max_dispatches=60, max_budget_usd=None, dry_run=False, allow_dirty=True)
        with mock.patch.dict(os.environ, {ENV_BACKLOG_BATCH: batch}), redirect_stdout(StringIO()):
            self.ports.driver_code = cli_feature.cmd_feature(args)

    def stage_run(self, ns: argparse.Namespace, on_closing=None) -> int:
        """The stage run of a phase, faked: records the stage; the finish phase writes the landing step into its orch log."""
        self.stages.append(ns.stage)
        phase = ns.stage.rsplit("/", 1)[-1]
        if phase == CHECK and self.cut_check_once:
            self.cut_check_once = False
            return 1
        if phase == FINISH:
            _write_landing(self.repo / WORK_DIR / ns.stage)
            _write_numbers(self.repo / WORK_DIR / self.batch())
        return 0

    def wake(self, retries: int = 0) -> None:
        with mock.patch.object(cli_wave, "cmd_run", self.stage_run), redirect_stdout(StringIO()):
            wake(self.repo, self.ports.as_ports(), _settings(self.git, retries=retries))

    def history_batch(self) -> str:
        return LoopState(self.repo).read_history()[0].batch

    def phase_status(self, batch: str) -> list[str]:
        return [p["status"] for p in pf.read_phases(argparse.Namespace(dir=str(self.repo), feature=batch))]

    def plan_runs(self) -> int:
        return sum(1 for args in self.ports.commands if BACKLOG_PLAN_CMD_NAME in args)

    def test_c1_both_phases_and_finish_run_in_order_in_one_wake_and_the_batch_lands(self) -> None:
        feature = self._feature("big job", "one.md")
        self.wake()

        batch = self.history_batch()
        self.assertEqual(self.stages, [f"{batch}/{PHASES_DIR}/{BUILD}", f"{batch}/{PHASES_DIR}/{CHECK}", f"{batch}/{PHASES_DIR}/{FINISH}"])
        self.assertEqual(self.lock_held, [True])
        self.assertEqual(self.plan_runs(), 1)
        row = LoopState(self.repo).read_history()[0]
        self.assertEqual((row.ids, row.result), ((feature,), BACKLOG_PHASE_SYNCED))
        self.assertNotIn(feature, [entry.id for entry in _store(self.repo).entries(include_blocked=True)])
        self.assertEqual(self.phase_status(batch), ["done", "done", "done"])
        self.assertTrue((self.repo / WORK_DIR / batch / BACKLOG_BATCH_PROMPT_FILE).is_file())

    def test_c2_cut_driver_resumes_at_phase_two_without_a_second_plan_run_and_lands(self) -> None:
        feature = self._feature("big job", "one.md")
        self.cut_check_once = True
        self.wake(retries=1)

        batch = self.history_batch()
        self.assertEqual(
            self.stages,
            [f"{batch}/{PHASES_DIR}/{BUILD}", f"{batch}/{PHASES_DIR}/{CHECK}", f"{batch}/{PHASES_DIR}/{CHECK}", f"{batch}/{PHASES_DIR}/{FINISH}"],
        )
        self.assertEqual(self.plan_runs(), 1)
        self.assertEqual(len(self.ports.sessions), 1)  # the one retry session after the cut
        row = LoopState(self.repo).read_history()[0]
        self.assertEqual((row.ids, row.result), ((feature,), BACKLOG_PHASE_SYNCED))
        self.assertNotIn(feature, [entry.id for entry in _store(self.repo).entries(include_blocked=True)])

    def test_c3_manual_second_phase_gives_up_with_no_retry_and_keeps_phase_one_done(self) -> None:
        feature = self._feature("big job", "one.md")
        self.check_done_when = MANUAL
        self.wake(retries=1)

        batch = self.history_batch()
        self.assertEqual(self.ports.sessions, [])  # a block that waits for a person gets no retry session
        self.assertEqual(self.phase_status(batch), ["done", "todo", "todo"])
        self.assertEqual(LoopState(self.repo).read_history()[0].result, BACKLOG_PHASE_GIVING_UP)
        blocked = {entry.id: entry.blocked for entry in _store(self.repo).entries(include_blocked=True)}
        self.assertIn("open the dashboard", blocked[feature] or "")

    def test_c4_a_later_feature_is_held_after_the_manual_block(self) -> None:
        first = self._feature("first job", "one.md")
        later = self._feature("second job", "two.md")
        self.check_done_when = MANUAL
        self.wake(retries=1)
        commands_before = list(self.ports.commands)
        self.wake(retries=1)

        self.assertEqual(self.ports.commands, commands_before)  # the second wake starts nothing
        self.assertEqual(len(LoopState(self.repo).read_history()), 1)
        open_ids = [entry.id for entry in _store(self.repo).entries()]
        self.assertEqual(open_ids, [later])
        self.assertTrue(any(f"Held back: {later}" in text for text in self.ports.sent))
        self.assertNotIn(later, LoopState(self.repo).read_history()[0].ids)
        self.assertIn(first, [entry.id for entry in _store(self.repo).entries(include_blocked=True)])
