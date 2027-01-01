"""The plan notice: one end message per plan `run` call (planned, or plan failed), no message for a dry run or another plan command, the batch case, the error cases that never change the exit code, and the plan entry script run through runpy with a held plan run lock."""

import contextlib
import io
import json
import logging
import os
import runpy
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_run_lock, run_notice
from pipeline.configuration import (
    AGENT_SESSION_ON,
    BACKLOG_LOOP_KEY,
    BACKLOG_LOOP_SENDER_KEY,
    BLOCKED_FILE,
    ENV_AGENT_SESSION,
    ENV_BACKLOG_BATCH,
    EXIT_BLOCKED,
    EXIT_LIMIT,
    EXIT_OK,
    GAPS_FILE,
    PHASES_DIR,
    PLAN_FILE,
)
from pipeline.entry import PHASES_SEP

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)  # the start of every fake plan run
T1 = T0 + timedelta(seconds=90)  # the end of every fake plan run
PLAN_ENTRY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plan.py")


class _Clock:
    """A fake clock: reads T0 until the test moves it to T1."""

    def __init__(self) -> None:
        self.value = T0

    def __call__(self) -> datetime:
        return self.value


class _Sent:
    """A fake sender: records every text, or raises ERROR instead when set."""

    def __init__(self, error: Exception | None = None) -> None:
        self.texts: list[str] = []
        self.error = error

    def __call__(self, text: str) -> bool:
        if self.error is not None:
            raise self.error
        self.texts.append(text)
        return True


def _task(folder: Path, tid: str, title: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{tid}.md").write_text(f"# {tid}: {title}\n\nbody\n", encoding="utf-8")


def _block(folder: Path, text: str, mtime: datetime) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / BLOCKED_FILE
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))


class PlanNoticeTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = os.path.join(tmp.name, "proj")
        os.makedirs(self.project)
        self.work = Path(self.project, ".work")
        self.clock = _Clock()
        self.sender = _Sent()
        self.costs = [1.0, 3.5]  # batch_cost at the start, then at the end

    def cost_of(self, _path: Path) -> float:
        return self.costs.pop(0)

    def drive(self, args: list[str], run=lambda: 0, environ=None) -> int:
        return run_notice.planner_run(args, run, lambda _work: self.sender, self.clock, cost_of=self.cost_of, environ=environ or {})

    def plan_run(self, code: int):
        """-> a run that moves the fake clock to the end time and exits with CODE."""

        def run() -> int:
            self.clock.value = T1
            return code

        return run

    def call(self, *extra: str) -> list[str]:
        return ["run", "--feature", "F", "--dir", self.project, *extra]

    def test_exit_zero_sends_planned_with_tasks_duration_and_cost(self):
        _task(self.work / "F", "task-1", "first feature task")
        _task(self.work / "F", "task-2", "second feature task")
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_OK)), EXIT_OK)
        self.assertEqual(len(self.sender.texts), 1)
        text = self.sender.texts[0]
        self.assertIn("proj F: planned", text)
        self.assertIn("Tasks: 2", text)
        self.assertIn("Duration: 1m", text)
        self.assertIn("Run cost $2.50", text)
        self.assertNotIn("Gaps:", text)

    def test_exit_limit_sends_planned_with_gap_count_from_gaps_file(self):
        _task(self.work / "F", "task-1", "first feature task")
        Path(self.work, "F", GAPS_FILE).write_text("GAPS:\n- gap one\n- gap two\n", encoding="utf-8")
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_LIMIT)), EXIT_LIMIT)
        self.assertEqual(len(self.sender.texts), 1)
        self.assertIn("proj F: planned", self.sender.texts[0])
        self.assertIn("Gaps: 2", self.sender.texts[0])

    def test_exit_other_than_zero_or_limit_sends_plan_failed_with_block_line(self):
        _block(self.work / "F", "Plan review refused the plan\nmore detail\n", T1)
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_BLOCKED)), EXIT_BLOCKED)
        self.assertEqual(len(self.sender.texts), 1)
        self.assertIn("proj F: plan failed", self.sender.texts[0])
        self.assertIn("Plan review refused the plan", self.sender.texts[0])
        self.assertNotIn("more detail", self.sender.texts[0])

    def test_failed_plan_without_block_file_names_exit_code(self):
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_BLOCKED)), EXIT_BLOCKED)
        self.assertIn("proj F: plan failed", self.sender.texts[0])
        self.assertIn("exit code 4", self.sender.texts[0])

    def test_block_file_older_than_start_is_not_named(self):
        _block(self.work / "F", "stale block\n", T0 - timedelta(hours=1))
        self.drive(self.call(), run=self.plan_run(EXIT_BLOCKED))
        self.assertIn("exit code 4", self.sender.texts[0])
        self.assertNotIn("stale block", self.sender.texts[0])

    def test_exception_is_reraised_unchanged_and_sends_plan_failed(self):
        def run() -> int:
            self.clock.value = T1
            raise RuntimeError("boom")

        with self.assertRaisesRegex(RuntimeError, "boom"):
            self.drive(self.call(), run=run)
        self.assertEqual(len(self.sender.texts), 1)
        self.assertIn("proj F: plan failed", self.sender.texts[0])
        self.assertIn("exit code 1", self.sender.texts[0])

    def test_system_exit_is_reraised_and_its_code_reported(self):
        def run() -> int:
            self.clock.value = T1
            raise SystemExit(2)

        with self.assertRaises(SystemExit) as caught:
            self.drive(self.call(), run=run)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("exit code 2", self.sender.texts[0])

    def test_a_plan_started_in_an_agent_session_sends_nothing(self):
        self.assertEqual(self.drive(self.call(), self.plan_run(0), environ={ENV_AGENT_SESSION: AGENT_SESSION_ON}), 0)
        self.assertEqual(self.sender.texts, [])

    def test_batch_run_is_silent_for_planned_and_failed_plans(self):
        batch = {ENV_BACKLOG_BATCH: "1"}
        self.costs = [1.0, 3.5, 1.0, 3.5]  # two runs: the start and end cost of each
        _task(self.work / "F", "task-1", "first feature task")
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_OK), environ=batch), EXIT_OK)
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_BLOCKED), environ=batch), EXIT_BLOCKED)
        self.assertEqual(self.sender.texts, [])

    def test_dry_run_and_other_plan_commands_send_nothing(self):
        calls = [
            ["run", "--feature", "F", "--dry-run", "--dir", self.project],
            ["check", "--stage", "S", "--dir", self.project],
            ["stage-init", "--stage", "S", "--goal", "g", "--dir", self.project],
            ["edit-task", "--stage", "S", "--id", "task-1", "--dir", self.project],
            ["run", "--dir", self.project],
            ["run", "--feature"],
        ]
        for args in calls:
            with self.subTest(args=args):
                ran: list[int] = []
                self.assertEqual(self.drive(args, run=lambda ran=ran: ran.append(1) or 0), 0)
                self.assertEqual(ran, [1])
        self.assertEqual(self.sender.texts, [])

    def test_failed_send_keeps_exit_code_and_logs_class_only(self):
        self.sender = _Sent(error=RuntimeError("secret detail"))
        with self.assertLogs("pipeline.run_notice", level="ERROR") as logs:
            self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_OK)), EXIT_OK)
        self.assertIn("RuntimeError", "".join(logs.output))
        self.assertNotIn("secret detail", "".join(logs.output))

    def test_failed_cost_read_keeps_exit_code(self):
        def broken(_path: Path) -> float:
            raise OSError("no metrics")

        with self.assertLogs("pipeline.run_notice", level="ERROR"):
            code = run_notice.planner_run(self.call(), self.plan_run(EXIT_BLOCKED), lambda _w: self.sender, self.clock, cost_of=broken)
        self.assertEqual(code, EXIT_BLOCKED)

    def write_phases(self, *rows: tuple[str, int]) -> None:
        """Write the Plan.md of feature F with one phase row per (folder name, task estimate)."""
        head = "| phase | goal | done_when | depends | paths | status | tasks |\n|---|---|---|---|---|---|---|\n"
        Path(self.work, "F").mkdir(parents=True)
        Path(self.work, "F", PLAN_FILE).write_text(head + "".join(f"| {name} | g | d |  | p | planned | {count} |\n" for name, count in rows), encoding="utf-8")

    def test_planned_phases_list_one_line_each_and_mark_unplanned_as_estimated(self):
        self.write_phases(("01-first", 2), ("02-second", 3))
        _task(self.work / "F" / PHASES_DIR / "01-first", "task-1", "first phase task")
        _task(self.work / "F" / PHASES_DIR / "01-first", "task-2", "second phase task")
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_OK)), EXIT_OK)
        text = self.sender.texts[0]
        self.assertIn("01-first: 2 tasks.", text)
        self.assertIn("02-second: 3 tasks (estimated).", text)
        self.assertNotIn("Phase ", text)
        self.assertIn("Tasks: 5", text)

    def test_phase_run_names_its_position_as_phase_n_of_m(self):
        self.write_phases(("01-first", 2), ("02-second", 1))
        _task(self.work / "F" / PHASES_DIR / "02-second", "task-1", "second phase task")
        args = ["run", "--feature", f"F{PHASES_SEP}02-second", "--dir", self.project]
        self.assertEqual(self.drive(args, run=self.plan_run(EXIT_OK)), EXIT_OK)
        text = self.sender.texts[0]
        self.assertIn("Phase 2/2: 02-second.", text)
        self.assertIn("01-first: 2 tasks (estimated).", text)
        self.assertIn("02-second: 1 tasks.", text)

    def test_plan_without_phases_keeps_the_task_count_only(self):
        _task(self.work / "F", "task-1", "first feature task")
        self.assertEqual(self.drive(self.call(), run=self.plan_run(EXIT_OK)), EXIT_OK)
        text = self.sender.texts[0]
        self.assertIn("Tasks: 1", text)
        self.assertNotIn("tasks", text.replace("Tasks", ""))
        self.assertNotIn("Phase ", text)


class PlanEntryNoticeTest(unittest.TestCase):
    """plan.py run as the entry script: a plan run refused by the held plan run lock ends before any model session and sends its plan failed message through the `none` sender (logged at INFO)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.project = os.path.join(tmp.name, "proj")
        os.makedirs(self.home)
        os.makedirs(self.project)
        Path(self.project, "pipeline.json").write_text("{}", encoding="utf-8")
        Path(self.project, "pipeline.local.json").write_text(json.dumps({BACKLOG_LOOP_KEY: {BACKLOG_LOOP_SENDER_KEY: "none"}}), encoding="utf-8")
        self.prompt = os.path.join(tmp.name, "prompt.md")
        Path(self.prompt).write_text("goal", encoding="utf-8")
        self.assertIsNone(plan_run_lock.take(self.project, "other-feature"))
        self.addCleanup(plan_run_lock.release, self.project)

    def test_refused_plan_run_logs_plan_failed_and_exits_blocked(self):
        argv = [PLAN_ENTRY, "run", "--feature", "F", "--prompt-file", self.prompt, "--dir", self.project]
        out = io.StringIO()
        with (
            mock.patch.object(sys, "argv", argv),
            mock.patch.dict(os.environ, {"HOME": self.home}),
            contextlib.redirect_stdout(out),
            self.assertLogs(level=logging.INFO) as logs,
            self.assertRaises(SystemExit) as caught,
        ):
            os.environ.pop(ENV_AGENT_SESSION, None)  # the suite may itself run in an agent session
            os.environ.pop(ENV_BACKLOG_BATCH, None)  # outside a batch even when the caller runs in one; patch.dict restores it
            runpy.run_path(PLAN_ENTRY, run_name="__main__")
        self.assertEqual(caught.exception.code, EXIT_BLOCKED)
        self.assertTrue(any("proj F: plan failed" in line for line in logs.output), logs.output)


if __name__ == "__main__":
    unittest.main()
