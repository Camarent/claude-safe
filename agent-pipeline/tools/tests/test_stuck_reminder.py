"""The stuck reminder of the backlog loop: one message for a watched run blocked at the same point for the limit, read only in the watched folder."""

import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))  # -I drops the script dir; the tests import the tool modules by name

import cs_backlog_loop  # needs the sys.path insert above
from pipeline import fixer_hook
from pipeline.backlog_state import BatchState, HistoryRow, LoopState
from pipeline.blocked_notice import blocked_notice
from pipeline.configuration import BLOCKED_FILE, BLOCKED_PHASE_HEADER, EV_SKIP, FIXER_FALLBACK_ASK, ORCH_LOG, PLAN_FILE, WORK_DIR
from pipeline.configuration.backlog_loop import (
    BACKLOG_LOOP_PAUSE_FILE,
    BACKLOG_LOOP_STUCK_HOURS,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_STUCK_STATE_FILE,
    RUN_NOTICE_FILE,
)
from pipeline.configuration.blocked_notice import BLOCKED_NOTICE_TOOLING
from pipeline.plan_phases import PHASE_HEAD
from pipeline.stuck_reminder import StuckPorts, remind
from tests.backlog_test_fakes import FakeGit, FakePorts, _settings

START = datetime(2026, 12, 25, 0, 0, tzinfo=UTC)
LIMIT_HOURS = BACKLOG_LOOP_STUCK_HOURS


class Clock:
    """The fake clock of a test: moved by the test, read by the reminder."""

    def __init__(self) -> None:
        self.at = START

    def now(self) -> datetime:
        return self.at

    def after(self, hours: float) -> None:
        self.at = START + timedelta(hours=hours)


class Watched:
    """A watched project folder with one stage: its log and its BLOCKED.md, written by the test."""

    def __init__(self, folder: Path, stage: str = "stage-a") -> None:
        self.folder = folder
        self.stage = stage
        self.stage_dir = folder / WORK_DIR / stage
        self.stage_dir.mkdir(parents=True)

    def log(self, *events: dict) -> None:
        with (self.stage_dir / ORCH_LOG).open("a", encoding="utf-8") as log:
            for event in events:
                log.write(json.dumps(event) + "\n")

    def block(self) -> None:
        (self.stage_dir / BLOCKED_FILE).write_text("the stage is blocked\n", encoding="utf-8")


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


class StuckReminderTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.loop = LoopState(root / "loop")
        self.clock = Clock()
        self.sent: list[str] = []
        self.live: set[Path] = set()
        self.ports = StuckPorts(now=self.clock.now, send=self._send, driver_live=lambda folder: folder in self.live)
        self.watched = Watched(root / "watched")

    def _send(self, text: str) -> bool:
        self.sent.append(text)
        return True

    def _remind(self, folders=None) -> None:
        remind(self.loop, folders or [self.watched.folder], self.ports, LIMIT_HOURS)

    def test_a_stop_older_than_the_limit_sends_one_message(self):
        self.watched.log({"ev": "report", "task": "task-1", "t": 1.0})
        self.watched.block()
        self._remind()
        self.assertEqual(self.sent, [])
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("task-1", self.sent[0])

    def _question(self) -> None:
        report = Path(fixer_hook.report_path(str(self.watched.stage_dir), FIXER_FALLBACK_ASK))
        report.parent.mkdir(exist_ok=True)
        report.write_text("ask id: a\nstep: s\ncause: plan\nstatus: needs-owner\nproof command: none\ndecision: keep the old flag?\n", encoding="utf-8")

    def test_a_stop_whose_question_already_went_out_sends_nothing(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._question()
        state_path = self.watched.stage_dir / RUN_NOTICE_FILE
        state_path.write_text("{}", encoding="utf-8")
        self.assertTrue(blocked_notice(self._send, None, str(state_path), str(self.watched.stage_dir), "watched / stage-a"))
        sent_before = len(self.sent)
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), sent_before)

    def test_a_second_block_at_the_same_log_point_gets_its_own_reminder(self):
        self.watched.block()  # no log event at all: a run that stops before its first step
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)
        os.utime(self.watched.stage_dir / BLOCKED_FILE, (1, 1))  # written again by the next run
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.clock.after(2 * LIMIT_HOURS)
        self._remind()
        self._remind()
        self.assertEqual(len(self.sent), 2)

    def test_a_stop_younger_than_the_limit_sends_nothing(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS - 1)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_live_driver_in_the_folder_sends_nothing(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self.live.add(self.watched.folder)
        self._remind()
        self.clock.after(LIMIT_HOURS + 1)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_stop_that_moved_to_another_step_restarts_the_clock(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS - 1)
        self.watched.log({"ev": "dispatch", "task": "task-2"})
        self._remind()
        self.clock.after(2 * LIMIT_HOURS - 2)  # 14 hours in: past the limit from the first stop, 7 hours from the move
        self._remind()
        self.assertEqual(self.sent, [])

    def test_progress_at_the_same_step_restarts_the_clock(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS - 1)
        self.watched.log({"ev": "script", "task": "task-1"})
        self._remind()
        self.clock.after(2 * LIMIT_HOURS - 2)  # 14 hours in: past the limit from the first stop, 7 hours from the progress
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_second_wake_at_the_same_stop_sends_nothing_more(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.clock.after(LIMIT_HOURS + 5)
        self._remind()
        self.assertEqual(len(self.sent), 1)

    def test_a_live_driver_after_the_message_does_not_repeat_it(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.live.add(self.watched.folder)
        self.clock.after(LIMIT_HOURS + 2)
        self._remind()
        self.live.discard(self.watched.folder)
        self.clock.after(LIMIT_HOURS + 3)  # 11 hours in: a restarted clock would send at 19 hours
        self._remind()
        self.clock.after(2 * LIMIT_HOURS + 3)  # 19 hours in
        self._remind()
        self.assertEqual(len(self.sent), 1)

    def test_a_corrupt_state_file_does_not_stop_the_reminder(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self.loop.folder.mkdir(parents=True, exist_ok=True)
        (self.loop.folder / BACKLOG_STUCK_STATE_FILE).write_text('{"truncated', encoding="utf-8")
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)

    def test_the_watched_folder_is_unchanged(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        before = _snapshot(self.watched.folder)
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(_snapshot(self.watched.folder), before)

    def test_the_state_lives_under_the_loop_folder_only(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.assertTrue((self.loop.folder / BACKLOG_STUCK_STATE_FILE).is_file())
        self.assertFalse((self.watched.folder / BACKLOG_STUCK_STATE_FILE).exists())

    def test_a_failing_folder_does_not_stop_the_next_one(self):
        broken = self.watched.folder.parent / "broken"
        healthy = Watched(self.watched.folder.parent / "healthy")
        healthy.log({"ev": "report", "task": "task-9"})
        healthy.block()
        self.ports = StuckPorts(now=self.clock.now, send=self._send, driver_live=self._live_or_raise(broken))
        with self.assertLogs("pipeline.stuck_reminder", level="ERROR"):
            self._remind([broken, healthy.folder])
            self.clock.after(LIMIT_HOURS)
            self._remind([broken, healthy.folder])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("task-9", self.sent[0])

    def _live_or_raise(self, broken: Path):
        def live(folder: Path) -> bool:
            if folder == broken:
                raise OSError("the watched folder cannot be read")
            return False

        return live

    def test_the_message_is_the_loop_layout_with_a_plain_reason(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        title, reason, stage, need = self.sent[0].splitlines()
        self.assertIn("backlog loop", title)
        self.assertIn("blocked", title)
        self.assertEqual(reason, "Reason: stuck 2 h at stage-a task-1: no progress and no live driver")
        self.assertEqual(stage, "Stage: stage-a")
        self.assertEqual(need, BLOCKED_NOTICE_TOOLING)

    def test_the_reminder_of_an_unsent_question_carries_the_question(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        self._question()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent[0].splitlines()[-1], f"Decision needed: {FIXER_FALLBACK_ASK}: keep the old flag?")

    def test_the_wake_sends_while_the_loop_is_paused(self):
        self.watched.log({"ev": "report", "task": "task-1"})
        self.watched.block()
        fake = FakePorts()
        ports = replace(fake.as_ports(), now=self.clock.now)
        settings = replace(_settings(FakeGit()), watched=(self.watched.folder,))
        self.loop.folder.mkdir(parents=True)
        (self.loop.folder / BACKLOG_LOOP_PAUSE_FILE).write_text("", encoding="utf-8")  # the loop is paused: its wake starts nothing

        def build(repo: Path) -> tuple:
            return ports, settings

        cs_backlog_loop.main(["run", "--project", str(self.loop.repo)], build)
        self.clock.after(LIMIT_HOURS)
        cs_backlog_loop.main(["run", "--project", str(self.loop.repo)], build)
        self.assertEqual(len(fake.sent), 1)

    def test_the_reason_and_stage_are_plain_text_with_one_line_each(self):
        self.watched.log({"ev": "report", "task": "token=s3cret\nINJECTED line `code`"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn("s3cret", self.sent[0])
        self.assertEqual(len(self.sent[0].splitlines()), 4)
        self.assertNotIn("`", self.sent[0])

    def test_a_stop_in_a_scratch_folder_sends_nothing(self):
        scratch = Watched(self.watched.folder, "s/tmp/x")
        scratch.log({"ev": "report", "task": "task-1"})
        scratch.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_stale_blocked_file_outside_the_stage_layouts_sends_nothing(self):
        deep = Watched(self.watched.folder, "old/deep/scratch/x")
        deep.log({"ev": "report", "task": "task-1"})
        deep.block()
        root_blocked = self.watched.folder / WORK_DIR / BLOCKED_FILE
        root_blocked.write_text("stale\n", encoding="utf-8")
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_feature_blocked_in_a_phase_sends_one_message_for_the_phase(self):
        phase = Watched(self.watched.folder, "feat/phases/01")
        phase.log({"ev": "report", "task": "task-1"})
        phase.block()
        feature_dir = self.watched.folder / WORK_DIR / "feat"
        (feature_dir / BLOCKED_FILE).write_text(BLOCKED_PHASE_HEADER.format(phase="01") + "\nsee phase\n", encoding="utf-8")
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("feat/phases/01", self.sent[0])

    def test_a_batch_the_history_records_as_given_up_sends_nothing(self):
        given_up = Watched(self.watched.folder, "b-gone")
        given_up.log({"ev": "report", "task": "task-1"})
        given_up.block()
        LoopState(self.watched.folder).append_history(HistoryRow(batch="b-gone", result=BACKLOG_PHASE_GIVING_UP, ids=(), self_fed=0, cost=0.0, chain_cost=0.0))
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_an_open_batch_without_a_blocked_file_sends_one_message_after_the_limit(self):
        LoopState(self.watched.folder).save_batch(
            BatchState(
                batch="b-open",
                ids=("x-1",),
                origins=("o",),
                titles=("t",),
                phase="running",
                replans=0,
                retries=0,
                resumes=0,
                started=START.isoformat(),
                note="",
            )
        )
        self._remind()
        self.assertEqual(self.sent, [])
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("b-open", self.sent[0])

    def _write_plan(self, feature: str, rows: tuple[tuple[str, str], ...]) -> None:
        """Write the Plan.md of FEATURE with one phase row per (phase dir, status) pair."""
        body = "".join(f"| {phase} | goal | done when | | | {status} | 1 |\n" for phase, status in rows)
        (self.watched.folder / WORK_DIR / feature / PLAN_FILE).write_text(PHASE_HEAD + body, encoding="utf-8")

    def test_a_landed_stage_with_a_leftover_block_file_sends_nothing(self):
        self.watched.log({"ev": EV_SKIP, "task": "local-merge"})
        self.watched.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_phase_of_a_finished_feature_with_a_leftover_block_file_sends_nothing(self):
        phase = Watched(self.watched.folder, "feat/phases/01-a")
        self._write_plan("feat", (("01-a", "done"), ("02-b", "done")))
        phase.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_a_done_phase_with_a_leftover_block_file_sends_nothing(self):
        phase = Watched(self.watched.folder, "feat/phases/01-a")
        self._write_plan("feat", (("01-a", "done"), ("02-b", "todo")))
        phase.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(self.sent, [])

    def test_an_open_later_phase_after_a_done_phase_still_sends(self):
        phase = Watched(self.watched.folder, "feat/phases/02-b")
        self._write_plan("feat", (("01-a", "done"), ("02-b", "todo")))
        phase.block()
        self._remind()
        self.clock.after(LIMIT_HOURS)
        self._remind()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("feat/phases/02-b", self.sent[0])


if __name__ == "__main__":
    unittest.main()
