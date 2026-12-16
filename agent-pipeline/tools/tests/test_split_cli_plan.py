"""Split of pipeline/cli_plan.py: every name the old module had is still importable from it; the batch group (_batch_args, _snapshot, _restore, cmd_batch) and the edit-task dependency helpers (_check_new_paths .. _after_depends) live in pipeline/cli_plan_batch.py; the line limit is checked in test_split_modules.py; pins: _batch_args parses one entry and rejects a bad one, _snapshot and _restore round-trip a stage dir, and build() keeps its subcommand list."""

import argparse
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_plan, cli_plan_batch, plan_run
from pipeline import plan_files as pf
from pipeline.configuration import OPEN_ASK_NOTICE, PLAN_REVIEW_SKIPPED_NOTICE, REUSE_OPT
from tests.support.tmpdirs import tracked_mkdtemp

# Every name the module defined before the split (cmd_batch and the edit helpers are reached through cli_plan).
NAMES_BEFORE_SPLIT = [
    "cmd_plan_init",
    "_validate_phase_args",
    "_resolve_deps",
    "_check_overlap",
    "_new_phase",
    "_place_phase",
    "cmd_phase",
    "cmd_phase_done",
    "mark_phase_done",
    "cmd_next_phase",
    "cmd_stage_init",
    "_insert",
    "cmd_task",
    "_known_deps",
    "_affected_value",
    "_check_room",
    "_check_wave",
    "_add_task",
    "_batch_args",
    "_snapshot",
    "_restore",
    "cmd_batch",
    "_check_new_paths",
    "_check_dep",
    "_add_depends",
    "_depends_report",
    "_apply_fields",
    "_after_depends",
    "_check_edit_args",
    "cmd_edit_task",
    "_report_check",
    "cmd_check",
    "cmd_amend",
    "cmd_dryrun",
    "cmd_testrun",
    "_blocked",
    "cmd_run",
    "_preflight_model",
    "build",
    "main",
]

# The helpers that moved to cli_plan_batch and are the same object there.
MOVED_TO_BATCH = ["_snapshot", "_restore", "_check_new_paths", "_check_dep", "_add_depends", "_depends_report", "_apply_fields", "_after_depends"]

SUBCOMMANDS = {
    "plan-init",
    "phase",
    "phase-done",
    "replan",
    "next-phase",
    "stage-init",
    "task",
    "batch",
    "edit-task",
    "copy-input",
    "amend",
    "acceptance",
    "check",
    "rewave",
    "dryrun",
    "testrun",
    "run",
}


class SplitCliPlanTest(unittest.TestCase):
    def test_every_name_before_the_split_is_importable(self):
        missing = [n for n in NAMES_BEFORE_SPLIT if not hasattr(cli_plan, n)]
        self.assertEqual(missing, [])

    def test_moved_helpers_are_the_same_object_in_the_new_module(self):
        for name in MOVED_TO_BATCH:
            with self.subTest(name=name):
                self.assertIs(getattr(cli_plan, name), getattr(cli_plan_batch, name))


class BatchBehaviourTest(unittest.TestCase):
    """Behaviour pins on the moved batch group, through cli_plan."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.a = argparse.Namespace(stage="s", dir=self.d)

    def test_batch_args_parses_one_valid_entry(self):
        entry = {"id": 3, "title": "t", "paths": "x.py", "test": "python3 -I x", "done": "d"}
        args = cli_plan._batch_args(self.a, 1, entry)
        self.assertEqual(args.id, "3")
        self.assertEqual(args.stage, "s")

    def test_batch_args_rejects_an_entry_that_sets_before(self):
        with self.assertRaises(pf.PlanError) as ctx:
            cli_plan._batch_args(self.a, 2, {"before": "task-1"})
        self.assertIn("task #2 must be a JSON object", str(ctx.exception))

    def test_snapshot_and_restore_round_trip_a_stage_dir(self):
        Path(self.d, "a.txt").write_bytes(b"one")
        Path(self.d, "b.txt").write_bytes(b"two")
        snap = cli_plan._snapshot(self.d)
        self.assertEqual(snap, {"a.txt": b"one", "b.txt": b"two"})
        Path(self.d, "a.txt").write_bytes(b"changed")
        Path(self.d, "new.txt").write_bytes(b"extra")
        cli_plan._restore(self.d, snap)
        self.assertEqual(sorted(os.listdir(self.d)), ["a.txt", "b.txt"])
        self.assertEqual(Path(self.d, "a.txt").read_bytes(), b"one")

    def test_snapshot_of_a_missing_dir_is_none(self):
        self.assertIsNone(cli_plan._snapshot(os.path.join(self.d, "missing")))

    def test_build_keeps_the_subcommand_list(self):
        parser = cli_plan.build()
        sub = next(act for act in parser._actions if isinstance(act, argparse._SubParsersAction))
        self.assertEqual(set(sub.choices), SUBCOMMANDS)


TASKS_WITH_TASK_ONE = "| task | what | owner | price | review |\n|---|---|---|---|---|\n| task-1 | a | dev | 1 | wave W1, haiku |\n"


class OpenAskNoticeTest(unittest.TestCase):
    """cs-plan task names the driver's open ask on stderr; a stage with no ask prints nothing."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.stage = os.path.join(self.d, ".work", "s")
        os.makedirs(self.stage)
        Path(self.stage, "TASKS.md").write_text(TASKS_WITH_TASK_ONE, encoding="utf-8")
        self.a = argparse.Namespace(stage="s", dir=self.d)

    def _add_task_two(self):
        args = cli_plan._batch_args(self.a, 1, {"id": 2, "title": "t", "paths": "x.py", "test": "python3 -I x", "done": "d"})
        return cli_plan.cmd_task(args)

    def test_open_ask_names_its_step_on_stderr(self):
        Path(self.stage, "BLOCKED.md").write_text("task-1: dev BLOCKED: boom\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self._add_task_two(), 0)
        self.assertEqual(err.getvalue().splitlines(), [OPEN_ASK_NOTICE.format(asks="task-1")])

    def test_stage_without_an_ask_prints_nothing(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self._add_task_two(), 0)
        self.assertEqual(err.getvalue(), "")


class PlanProblemNoticeTest(unittest.TestCase):
    """cs-plan run stops on a plan problem with exit 2 and says the plan review did not run."""

    def test_plan_problem_says_the_review_did_not_run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = plan_run._plan_problems_out(["tasks: task-1 has no Test line"])
        self.assertEqual(rc, 2)
        self.assertIn(PLAN_REVIEW_SKIPPED_NOTICE, out.getvalue().splitlines())

    def test_notice_names_the_reuse_option(self):
        self.assertIn(REUSE_OPT, PLAN_REVIEW_SKIPPED_NOTICE)


def _orchestrator_md() -> Path:
    """-> the ORCHESTRATOR.md of this checkout, found by walking up from this test file."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "agent-pipeline" / "ORCHESTRATOR.md"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("agent-pipeline/ORCHESTRATOR.md not found above this test file")


class ReRunGuidanceTest(unittest.TestCase):
    """The ORCHESTRATOR.md bullet that tells the lead how to re-run a BLOCKED plan names the reuse option."""

    def test_blocked_plan_bullet_names_the_reuse_option(self):
        lines = _orchestrator_md().read_text(encoding="utf-8").splitlines()
        bullets = [ln for ln in lines if ln.startswith("- A plan that ends BLOCKED is never re-sliced")]
        self.assertEqual(len(bullets), 1)
        self.assertIn(REUSE_OPT, bullets[0])


if __name__ == "__main__":
    unittest.main()
