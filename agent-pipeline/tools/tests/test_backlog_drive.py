"""The drive of a backlog-loop batch with fake ports: the plan run, the one re-plan with the gaps, the driver run, the retry sessions and the saved phase and counters."""

import json
import sys
import time
import unittest
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import backlog_batch
from pipeline.backlog_drive import BacklogDriveError, DriveSettings, drive
from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_state import BatchState, LoopState
from pipeline.configuration import (
    BACKLOG_BATCH_PROMPT_FILE,
    BACKLOG_LOOP_LOG_FILE,
    BACKLOG_MANUAL_BLOCK,
    BACKLOG_NO_BLOCKS,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_PHASE_LANDED,
    BACKLOG_PHASE_PLANNED,
    BACKLOG_PHASE_PREPARED,
    BACKLOG_PLAN_CMD_NAME,
    BACKLOG_REASON_DRIVER_EXIT,
    BACKLOG_REASON_MANUAL,
    BACKLOG_REASON_NEEDS_LEAD,
    BACKLOG_REASON_NO_LANDING,
    BACKLOG_REASON_PLAN_EXIT,
    BACKLOG_REASON_SAME_BLOCK,
    BLOCKED_FILE,
    DONE,
    DRIVER_CMD_NAME,
    ENV_BACKLOG_BATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    EXIT_BLOCKED,
    EXIT_LIMIT,
    FIX_CAUSES,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_NEEDS_OWNER,
    FIX_PARTIAL,
    FIX_RUN_FAILED,
    FIXER_FALLBACK_ASK,
    FIXES_DIR,
    GAPS_FILE,
    LANDING_STEPS,
    ORCH_LOG,
    REPORTS_DIR,
    REUSE_OPT,
    RUN_MODE,
    TASKS_FILE,
    WORK_DIR,
)
from pipeline.configuration.ask_causes import CASE_LAST_RESORT
from pipeline.configuration.entry_flow import RERUN_FIXED, RERUN_THERE
from pipeline.fixer_hook import report_path
from pipeline.fixer_metrics import read_runs, record_run
from tests.support.tmpdirs import tracked_mkdtemp

BATCH = "backlog-auto-1"
STARTED = "2026-12-25T10:00:00+00:00"
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
LAND_STEP = LANDING_STEPS[0]


class _Fakes:
    """Scripted plan and driver exit codes, a model session that records its prompts, and the calls made. A driver entry is (code, lands): lands writes the landing step to the stage orch log."""

    def __init__(self, folder: Path, plan: list[int], driver: list[tuple[int, bool]], session_error: Exception | None = None) -> None:
        self.folder = folder
        self.plan = list(plan)
        self.driver = list(driver)
        self.session_error = session_error
        self.calls: list[tuple[str, list[str], dict[str, str], Path]] = []
        self.prompts: list[str] = []
        self.session_count = 0
        self.sent: list[str] = []
        self.on_session: Callable[[], object] = lambda: None  # what the session writes

    def command(self, args, cwd, env, log_path) -> int:
        argv = list(args)
        if argv[0] == BACKLOG_PLAN_CMD_NAME:
            self.calls.append(("plan", argv, dict(env or {}), log_path))
            return self.plan.pop(0)
        self.calls.append(("driver", argv, dict(env or {}), log_path))
        code, lands = self.driver.pop(0)
        if code == 0 and lands:
            _write_orch(self.folder, [{"ev": EV_REPORT, "task": LAND_STEP, "verdict": DONE}])
        return code

    def session(self, prompt, cwd, env) -> dict[str, float]:
        self.session_count += 1
        self.prompts.append(prompt)
        self.on_session()
        if self.session_error is not None:
            raise self.session_error
        return {"input": 10, "output": 5, "cost_usd": 0.25}

    def ports(self) -> LoopPorts:
        return LoopPorts(command=self.command, session=self.session, send=lambda text: not self.sent.append(text), now=lambda: NOW)

    def kinds(self) -> list[str]:
        return [c[0] for c in self.calls]


def _write_orch(folder: Path, events: list[dict[str, Any]]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ORCH_LOG).write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def _batch(**changes: Any) -> BatchState:
    base: dict[str, Any] = {
        "batch": BATCH,
        "ids": ("L1",),
        "origins": ("cli",),
        "titles": ("fix parser",),
        "phase": BACKLOG_PHASE_PREPARED,
        "replans": 0,
        "retries": 0,
        "resumes": 0,
        "started": STARTED,
        "note": "",
    }
    base.update(changes)
    return BatchState(**base)


class DriveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tracked_mkdtemp())
        self.folder = self.repo / WORK_DIR / BATCH
        self.folder.mkdir(parents=True)
        (self.folder / BACKLOG_BATCH_PROMPT_FILE).write_text("Plan the batch.\n", encoding="utf-8")
        (self.folder / GAPS_FILE).write_text("gap one\n", encoding="utf-8")
        self.loop = LoopState(self.repo)
        self.settings = DriveSettings(repo=self.repo, launcher=None, replans=1, retries=2, block_files=lambda batch: ("BLOCKED.md",))

    def _run(self, fakes: _Fakes, state: BatchState | None = None) -> BatchState:
        start = state or _batch()
        self.loop.save_batch(start)
        return drive(start, self.loop, fakes.ports(), self.settings)

    def test_plan_then_driver_lands(self) -> None:
        fakes = _Fakes(self.folder, plan=[0], driver=[(0, True)])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.kinds(), ["plan", "driver"])
        saved = self.loop.load_batch()
        self.assertIsNotNone(saved)
        self.assertEqual(saved.phase if saved else None, BACKLOG_PHASE_LANDED)

    def test_a_folder_with_only_tasks_md_plans_with_reuse(self) -> None:
        (self.folder / TASKS_FILE).write_text("- task-1\n", encoding="utf-8")
        fakes = _Fakes(self.folder, plan=[0], driver=[(0, True)])
        self._run(fakes)
        self.assertIn(REUSE_OPT, fakes.calls[0][1])

    def test_a_folder_with_only_a_report_plans_with_reuse(self) -> None:
        (self.folder / REPORTS_DIR).mkdir()
        (self.folder / REPORTS_DIR / "report-a1.md").write_text("VERDICT: DONE\n", encoding="utf-8")
        fakes = _Fakes(self.folder, plan=[0], driver=[(0, True)])
        self._run(fakes)
        self.assertIn(REUSE_OPT, fakes.calls[0][1])

    def test_limit_exit_replans_once_with_gaps_and_reuse(self) -> None:
        fakes = _Fakes(self.folder, plan=[EXIT_LIMIT, 0], driver=[(0, True)])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.kinds(), ["plan", "plan", "driver"])
        self.assertNotIn(REUSE_OPT, fakes.calls[0][1])
        self.assertIn(REUSE_OPT, fakes.calls[1][1])
        self.assertIn("gap one", (self.folder / BACKLOG_BATCH_PROMPT_FILE).read_text(encoding="utf-8"))
        self.assertEqual(final.replans, 1)
        self.assertEqual(fakes.session_count, 0)

    def test_second_limit_exit_runs_a_retry_session(self) -> None:
        fakes = _Fakes(self.folder, plan=[EXIT_LIMIT, EXIT_LIMIT, 0], driver=[(0, True)])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.kinds(), ["plan", "plan", "plan", "driver"])
        self.assertEqual(fakes.session_count, 1)
        self.assertEqual(final.retries, 1)

    def test_plan_failures_give_up_after_two_sessions(self) -> None:
        fakes = _Fakes(self.folder, plan=[4, 4, 4], driver=[])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(final.note, BACKLOG_REASON_PLAN_EXIT.format(code=4))
        self.assertEqual(fakes.session_count, 2)
        self.assertEqual(fakes.kinds(), ["plan", "plan", "plan"])

    def test_driver_failure_runs_the_driver_again_after_each_session(self) -> None:
        fakes = _Fakes(self.folder, plan=[0], driver=[(2, False), (2, False), (2, False)])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(final.note, BACKLOG_REASON_DRIVER_EXIT.format(code=2))
        self.assertEqual(fakes.kinds(), ["plan", "driver", "driver", "driver"])
        self.assertEqual(fakes.session_count, 2)

    def test_driver_exit_zero_without_landing_is_a_block(self) -> None:
        fakes = _Fakes(self.folder, plan=[0], driver=[(0, False), (0, False), (0, False)])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(final.note, BACKLOG_REASON_NO_LANDING)
        self.assertEqual(fakes.session_count, 2)

    def _driver_writes_block(self, fakes: _Fakes, text: str) -> None:
        """Make the driver run write the block file, as the feature phase does when it blocks."""
        driver_command = fakes.command

        def command(args, cwd, env, log_path) -> int:
            if list(args)[0] != BACKLOG_PLAN_CMD_NAME:
                (self.folder / BLOCKED_FILE).write_text(text, encoding="utf-8")
            return driver_command(args, cwd, env, log_path)

        fakes.command = command

    def test_a_manual_block_gives_up_at_once_with_retries_left(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False)])
        self._driver_writes_block(fakes, f"phase p1: {BACKLOG_MANUAL_BLOCK} (not run by the driver): `make x`\nWhen it holds, mark the phase done and rerun.\n")
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(final.note, BACKLOG_REASON_MANUAL.format(check=f"phase p1: {BACKLOG_MANUAL_BLOCK} (not run by the driver): `make x`"))
        self.assertEqual(fakes.session_count, 0)
        self.assertEqual(fakes.kinds(), ["driver"])

    def test_a_plan_over_the_limit_is_told_and_run_without_a_session_or_a_retry(self) -> None:
        size = "TASKS.md has 41 tasks not yet started, the limit is 30"
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
        self._driver_writes_block(fakes, f"{size} (setting max_tasks). The plan is kept\n")
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual((final.phase, final.retries, fakes.session_count, fakes.kinds()), (BACKLOG_PHASE_LANDED, 0, 0, ["driver", "driver"]))
        (text,) = fakes.sent
        self.assertIn(f"{BATCH}: the plan is kept and the loop runs all of it.", text)
        self.assertIn(size, text)
        (self.folder / ORCH_LOG).unlink()
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (EXIT_BLOCKED, False)])
        self._driver_writes_block(fakes, f"{size} (setting max_tasks). The plan is kept\n")
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual((final.phase, fakes.session_count, len(fakes.sent)), (BACKLOG_PHASE_GIVING_UP, 0, 1))  # a driver that asks the same again ends it

    def _block_on_ask(self, status: str | None) -> Path:
        """The driver writes a block that names the fallback ask, and the ask's fix report says STATUS (no report when None). -> the report path."""
        (self.folder / FIXES_DIR).mkdir(parents=True, exist_ok=True)
        report = Path(report_path(str(self.folder), FIXER_FALLBACK_ASK))
        report.unlink(missing_ok=True)
        if status is not None:
            report.write_text(f"ask id: {FIXER_FALLBACK_ASK}\nstep: s1\ncause: code\nstatus: {status}\nproof command: pytest\n\nbody\n", encoding="utf-8")
        return report

    def test_a_fix_report_that_gives_the_ask_back_gives_up_at_once_with_retries_left(self) -> None:
        for status in (FIX_NEEDS_LEAD, FIX_NEEDS_OWNER):
            with self.subTest(status=status):
                report = self._block_on_ask(status)
                fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False)])
                self._driver_writes_block(fakes, f"{FIXER_FALLBACK_ASK}: dev BLOCKED\n")
                final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
                self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
                self.assertEqual(final.note, BACKLOG_REASON_NEEDS_LEAD.format(ask=FIXER_FALLBACK_ASK, report=str(report), status=status))
                self.assertEqual(fakes.session_count, 0)
                self.assertEqual(fakes.kinds(), ["driver"])

    def test_a_session_that_leaves_the_block_as_it_was_ends_the_batch(self) -> None:
        """Two retry sessions of the batch of 2027-01-01 could not act on the open ask, and the driver ran again after each: 0.72 USD."""
        for status in (FIX_FIXED, FIX_PARTIAL, None):
            with self.subTest(status=status):
                self._block_on_ask(status)
                fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False)])
                self._driver_writes_block(fakes, f"{FIXER_FALLBACK_ASK}: dev BLOCKED\n")
                final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
                self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
                self.assertEqual(final.note, BACKLOG_REASON_SAME_BLOCK.format(reason=BACKLOG_REASON_DRIVER_EXIT.format(code=EXIT_BLOCKED)))
                self.assertEqual((fakes.session_count, fakes.kinds()), (1, ["driver"]))
                self.assertIn(report_path(str(self.folder), FIXER_FALLBACK_ASK), fakes.prompts[0])

    def _after(self, act: Callable[[], object]) -> str:
        """-> the phase a blocked batch ends in when its one retry session does ACT and a second driver run would land."""
        (self.folder / ORCH_LOG).unlink(missing_ok=True)
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
        self._driver_writes_block(fakes, f"{FIXER_FALLBACK_ASK}: dev BLOCKED\n")
        fakes.on_session = act
        return self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED)).phase

    def test_a_session_that_logs_progress_gets_a_new_driver_run(self) -> None:
        """A `retry --verify` writes a report event and no retry: batch backlog-auto-20261228-015606 went on for hundreds of events after one."""
        for event, want in (
            ({"ev": EV_RETRY, "t": time.time(), "note": "fixed"}, BACKLOG_PHASE_LANDED),
            ({"ev": EV_SKIP}, BACKLOG_PHASE_LANDED),
            ({"ev": EV_REPORT, "verdict": DONE}, BACKLOG_PHASE_LANDED),
            ({"ev": EV_REPORT, "verdict": "PASS"}, BACKLOG_PHASE_LANDED),
            ({"ev": EV_REPORT, "verdict": "FAIL"}, BACKLOG_PHASE_GIVING_UP),
        ):
            with self.subTest(event=event):
                self.assertEqual(self._after(partial(_write_orch, self.folder, [{"task": FIXER_FALLBACK_ASK, **event}])), want)

    def test_the_packs_and_the_sessions_of_the_examiners_are_no_progress(self) -> None:
        """Their steps say DONE for work that no entry has a verdict from yet."""
        for task in ("exam-pack", "exam-s1", "exam-s2-2"):
            with self.subTest(task=task):
                self.assertEqual(self._after(partial(_write_orch, self.folder, [{"ev": EV_REPORT, "task": task, "verdict": DONE}])), BACKLOG_PHASE_GIVING_UP)

    def test_a_rerun_of_the_proof_scripts_is_progress_only_when_it_shows_something_else(self) -> None:
        """Its step says DONE whatever the scripts show."""
        record = self.folder / "audits" / "exam-rerun-L7.json"
        record.parent.mkdir(parents=True, exist_ok=True)

        def rerun(state: str) -> None:
            record.write_text(json.dumps({"head": str(time.time()), "findings": {"E1": {"state": state, "said": "x"}}}), encoding="utf-8")
            _write_orch(self.folder, [{"ev": EV_REPORT, "task": "exam-rerun-2", "verdict": DONE}])

        for state, want in ((RERUN_THERE, BACKLOG_PHASE_GIVING_UP), (RERUN_FIXED, BACKLOG_PHASE_LANDED)):
            with self.subTest(state=state):
                rerun(RERUN_THERE)
                self.assertEqual(self._after(partial(rerun, state)), want)

    def test_a_session_that_corrects_the_plan_or_changes_the_block_gets_a_new_driver_run(self) -> None:
        for name in ("task-4.md", TASKS_FILE, BLOCKED_FILE):
            with self.subTest(name=name):
                act = partial((self.folder / name).write_text, f"{FIXER_FALLBACK_ASK}: other\n", encoding="utf-8")
                self.assertEqual(self._after(act), BACKLOG_PHASE_LANDED)

    def test_a_session_that_writes_a_fixed_report_gets_a_new_driver_run(self) -> None:
        for status in (FIX_PARTIAL, None):
            with self.subTest(status=status):
                self._block_on_ask(status)
                fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
                fakes.on_session = lambda: self._block_on_ask(FIX_FIXED)
                self._driver_writes_block(fakes, f"{FIXER_FALLBACK_ASK}: dev BLOCKED\n")
                final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
                self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
                self.assertEqual(fakes.session_count, 1)

    def test_a_lead_retry_of_the_needs_lead_ask_starts_it_over(self) -> None:
        self._block_on_ask(FIX_NEEDS_LEAD)
        _write_orch(self.folder, [{"ev": EV_RETRY, "task": FIXER_FALLBACK_ASK, "t": time.time(), "note": "lead retry"}])
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
        fakes.on_session = lambda: self._block_on_ask(FIX_FIXED)
        self._driver_writes_block(fakes, f"{FIXER_FALLBACK_ASK}: dev BLOCKED\n")
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.session_count, 1)

    def test_a_needs_lead_report_written_after_a_lead_retry_gives_up_at_once(self) -> None:
        _write_orch(self.folder, [{"ev": EV_RETRY, "task": FIXER_FALLBACK_ASK, "t": time.time() - 10, "note": "lead retry"}])
        report = self._block_on_ask(FIX_NEEDS_LEAD)
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False)])
        self._driver_writes_block(fakes, f"{FIXER_FALLBACK_ASK}: dev BLOCKED\n")
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(final.note, BACKLOG_REASON_NEEDS_LEAD.format(ask=FIXER_FALLBACK_ASK, report=str(report), status=FIX_NEEDS_LEAD))
        self.assertEqual(fakes.session_count, 0)
        self.assertEqual(fakes.kinds(), ["driver"])

    def test_another_block_with_an_unrelated_block_file_still_retries(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
        fakes.on_session = lambda: self._block_on_ask(FIX_FIXED)
        self._driver_writes_block(fakes, "phase p1: done_when failed\n")
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.session_count, 1)

    def test_a_stale_manual_block_file_does_not_give_up_a_new_block(self) -> None:
        (self.folder / BLOCKED_FILE).write_text(f"phase p1: {BACKLOG_MANUAL_BLOCK} (not run by the driver): `make x`\n", encoding="utf-8")
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.session_count, 1)

    def test_a_blocked_exit_without_a_block_file_still_retries(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[(EXIT_BLOCKED, False), (0, True)])
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.session_count, 1)

    def test_resume_in_planned_runs_the_driver_only(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[(0, True)])
        final = self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(fakes.kinds(), ["driver"])

    def test_driver_command_is_the_default_driver_run_with_batch(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[(0, True)])
        self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(fakes.calls[0][1], [DRIVER_CMD_NAME, RUN_MODE, BATCH])

    def test_driver_command_splits_the_launcher_setting(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[(0, True)])
        self.settings = DriveSettings(repo=self.repo, launcher='my-wave --flag "x y"', replans=1, retries=2, block_files=lambda b: ())
        self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))
        self.assertEqual(fakes.calls[0][1], ["my-wave", "--flag", "x y", RUN_MODE, BATCH])

    def test_every_command_gets_the_batch_env_and_the_loop_log(self) -> None:
        fakes = _Fakes(self.folder, plan=[EXIT_LIMIT, 0], driver=[(0, True)])
        self._run(fakes)
        for _kind, _argv, env, log_path in fakes.calls:
            self.assertEqual(env, {ENV_BACKLOG_BATCH: BATCH})
            self.assertEqual(log_path, self.folder / BACKLOG_LOOP_LOG_FILE)

    def test_retry_prompt_names_batch_blocks_and_attempts(self) -> None:
        fakes = _Fakes(self.folder, plan=[0], driver=[(2, False), (0, True)])
        self._run(fakes)
        self.assertEqual(fakes.session_count, 1)
        prompt = fakes.prompts[0]
        self.assertIn(BATCH, prompt)
        self.assertIn("BLOCKED.md", prompt)
        self.assertIn("Retry sessions so far: 1", prompt)
        self.assertIn("another approach", prompt)

    def test_retry_prompt_says_none_without_block_files(self) -> None:
        fakes = _Fakes(self.folder, plan=[0], driver=[(2, False), (0, True)])
        self.settings = DriveSettings(repo=self.repo, launcher=None, replans=1, retries=2, block_files=lambda b: ())
        self._run(fakes)
        self.assertIn(f"Block files: {BACKLOG_NO_BLOCKS}.", fakes.prompts[0])

    def test_each_session_is_recorded_as_a_fixer_run(self) -> None:
        fakes = _Fakes(self.folder, plan=[0], driver=[(2, False), (2, False), (0, True)])
        self._run(fakes)
        runs = read_runs(self.folder)
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["status"], FIX_RUN_FAILED)  # it wrote no fix report
        self.assertEqual(runs[0]["tokens"], 15)
        self.assertEqual(runs[0]["cost_usd"], 0.25)
        self.assertEqual(runs[0]["ask_ids"], [FIXER_FALLBACK_ASK])

    def test_a_session_on_a_block_without_an_ask_writes_a_fix_report_with_a_cause(self) -> None:
        fakes = _Fakes(self.folder, plan=[4, 0], driver=[(0, True)])
        fakes.on_session = lambda: self._block_on_ask(FIX_FIXED)
        self._run(fakes)
        prompt = fakes.prompts[0]
        self.assertIn(report_path(str(self.folder), FIXER_FALLBACK_ASK), prompt)
        self.assertIn(f"one cause of {', '.join(FIX_CAUSES)}", prompt)
        self.assertEqual([r["status"] for r in read_runs(self.folder)], [FIX_FIXED])

    def _block_on_look(self, driver: list[tuple[int, bool]], verdict: str = "FIXES", **fields: Any) -> tuple[_Fakes, BatchState]:
        """-> (the fakes, the end) of a batch whose driver blocks on a look of an examiner with VERDICT; FIELDS: of its report event."""
        sent = {"ev": "dispatch", "id": "a1", "task": "audit-exam-L1-2", "role": "examiner"}
        _write_orch(self.folder, [sent, {**sent, "ev": EV_REPORT, "verdict": verdict, "file": "r.md", **fields}])
        fakes = _Fakes(self.folder, plan=[], driver=driver)
        self._driver_writes_block(fakes, f"audit-exam-L1-2: examiner verdict {verdict}\n")
        return fakes, self._run(fakes, _batch(phase=BACKLOG_PHASE_PLANNED))

    def test_a_block_on_project_code_that_needs_the_lead_gives_up_at_once(self) -> None:
        fakes, final = self._block_on_look([(EXIT_BLOCKED, False)], marks={"no_fix": "the library"})
        self.assertEqual((final.phase, fakes.session_count, fakes.kinds()), (BACKLOG_PHASE_GIVING_UP, 0, ["driver"]))
        self.assertIn("a decision", final.note)
        record_run(self.folder, ask_ids=["audit-exam-L1-3"], start=time.time(), end=time.time(), status=FIX_NEEDS_LEAD, case=CASE_LAST_RESORT, rungs={})
        fakes, final = self._block_on_look([(EXIT_BLOCKED, False)])
        self.assertEqual((final.phase, fakes.session_count, fakes.kinds()), (BACKLOG_PHASE_GIVING_UP, 0, ["driver"]))
        self.assertIn("last try failed", final.note)

    def test_a_missing_escalation_runs_the_driver_again_without_a_session(self) -> None:
        fakes, final = self._block_on_look([(EXIT_BLOCKED, False), (0, True)])
        self.assertEqual((final.phase, final.retries, fakes.session_count), (BACKLOG_PHASE_LANDED, 1, 0))
        fakes, final = self._block_on_look([(EXIT_BLOCKED, False), (EXIT_BLOCKED, False)])  # the same block again
        self.assertEqual((final.phase, final.retries, fakes.session_count), (BACKLOG_PHASE_GIVING_UP, 1, 0))
        self.settings = replace(self.settings, retries=0)
        fakes, final = self._block_on_look([(EXIT_BLOCKED, False)])
        self.assertEqual((final.phase, fakes.kinds()), (BACKLOG_PHASE_GIVING_UP, ["driver"]))

    def test_a_block_of_the_pipeline_gets_a_session(self) -> None:
        fakes, final = self._block_on_look([(EXIT_BLOCKED, False)], "BLOCKED")
        self.assertEqual((final.phase, fakes.session_count), (BACKLOG_PHASE_GIVING_UP, 1))
        self.assertNotIn("is project code", final.note)

    def test_extra_fixer_attempts_count_against_retry_sessions(self) -> None:
        # one extra fixer attempt stored in the batch folder uses one of the two retry sessions
        record_run(self.folder, ask_ids=["L1"], start=time.time(), end=time.time(), status=FIX_NEEDS_LEAD, extra=True)
        fakes = _Fakes(self.folder, plan=[0], driver=[(2, False), (2, False)])
        final = self._run(fakes)
        self.assertEqual((final.phase, fakes.session_count), (BACKLOG_PHASE_GIVING_UP, 1))

    def test_a_session_that_dies_is_saved_and_counts_toward_the_limit(self) -> None:
        dying = _Fakes(self.folder, plan=[4], driver=[], session_error=RuntimeError("session cut"))
        with self.assertRaises(RuntimeError):
            self._run(dying)
        saved = self.loop.load_batch()
        if saved is None:
            self.fail("the dying session left no saved batch")
        self.assertEqual(saved.retries, 1)
        self.assertEqual(saved.phase, BACKLOG_PHASE_PREPARED)
        self.assertEqual(read_runs(self.folder)[0]["status"], FIX_RUN_FAILED)
        resumed = _Fakes(self.folder, plan=[4, 4, 4], driver=[])
        final = drive(saved, self.loop, resumed.ports(), self.settings)
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(resumed.session_count, 1)

    def test_missing_gaps_on_limit_exit_is_a_block(self) -> None:
        (self.folder / GAPS_FILE).unlink()
        fakes = _Fakes(self.folder, plan=[EXIT_LIMIT, EXIT_LIMIT, EXIT_LIMIT], driver=[])
        final = self._run(fakes)
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertIn(GAPS_FILE, final.note)
        self.assertEqual(fakes.session_count, 2)

    def test_a_replan_that_dies_is_saved_and_not_planned_again(self) -> None:
        fakes = _Fakes(self.folder, plan=[EXIT_LIMIT], driver=[])
        plan_run = fakes.command

        def replan_dies(args, cwd, env, log_path) -> int:
            if REUSE_OPT in list(args):
                raise RuntimeError("re-plan cut")
            return plan_run(args, cwd, env, log_path)

        self.loop.save_batch(_batch())
        with self.assertRaises(RuntimeError):
            drive(_batch(), self.loop, replace(fakes.ports(), command=replan_dies), self.settings)
        saved = self.loop.load_batch()
        if saved is None:
            self.fail("the dying re-plan left no saved batch")
        self.assertEqual(saved.replans, 1)
        self.assertEqual(saved.phase, BACKLOG_PHASE_PREPARED)
        self.assertEqual(saved.retries, 0)
        resumed = _Fakes(self.folder, plan=[EXIT_LIMIT, 4, 4], driver=[])
        final = drive(saved, self.loop, resumed.ports(), self.settings)
        self.assertEqual(final.phase, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(final.replans, 1)
        self.assertEqual(resumed.kinds(), ["plan", "plan", "plan"])
        self.assertEqual(resumed.session_count, 2)

    def test_a_gap_step_that_dies_is_repeated_on_resume_and_re_plans_once(self) -> None:
        fakes = _Fakes(self.folder, plan=[EXIT_LIMIT], driver=[])
        with mock.patch.object(backlog_batch, "add_gaps", side_effect=RuntimeError("gaps cut")), self.assertRaises(RuntimeError):
            self._run(fakes)
        saved = self.loop.load_batch()
        if saved is None:
            self.fail("the dying gap step left no saved batch")
        self.assertEqual(saved.replans, 0)
        self.assertEqual(saved.phase, BACKLOG_PHASE_PREPARED)
        resumed = _Fakes(self.folder, plan=[EXIT_LIMIT, 0], driver=[(0, True)])
        final = drive(saved, self.loop, resumed.ports(), self.settings)
        self.assertEqual(final.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(final.replans, 1)
        self.assertEqual(resumed.kinds(), ["plan", "plan", "driver"])
        self.assertIn("gap one", (self.folder / BACKLOG_BATCH_PROMPT_FILE).read_text(encoding="utf-8"))

    def test_a_phase_the_drive_does_not_start_from_is_refused(self) -> None:
        fakes = _Fakes(self.folder, plan=[], driver=[])
        with self.assertRaises(BacklogDriveError):
            self._run(fakes, _batch(phase="synced"))
        self.assertEqual(fakes.calls, [])
