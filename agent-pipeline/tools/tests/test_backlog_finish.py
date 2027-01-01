"""The finish of a backlog-loop batch: landed (update, sync, list stale, close) and given up (block, park). Every outside call is a fake port, so no git, sync or Telegram runs."""

import json
import sys
import unittest
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_file import BacklogStore
from pipeline.backlog_finish import finish_given_up, finish_landed
from pipeline.backlog_outcomes import outcomes
from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_state import BatchState, LoopState
from pipeline.configuration import BACKLOG_LIST_STALE_CMD, BACKLOG_LIST_STALE_EXIT, BACKLOG_LIST_STALE_LOG_FILE, BACKLOG_PHASE_LANDED, BACKLOG_SYNC_CMD
from tests.support.tmpdirs import tracked_mkdtemp

SYNC_SCRIPT = BACKLOG_SYNC_CMD.split()[0]
STALE_NAMES = ("claude/agents/old.md", "claude/tools/gone.py")
RELEASE = "master"


class Calls:
    """Records every fake call in order. `codes` gives the exit code per command word, `stale` the lines list-stale writes."""

    def __init__(self, codes: Mapping[str, int] | None = None) -> None:
        self.events: list[str] = []
        self.argv: list[tuple[str, ...]] = []  # the full argument list of each command, ref included
        self.codes = dict(codes or {})

    def command(self, args: Sequence[str], cwd: Path, env: Mapping[str, str] | None, log: Path) -> int:
        word = args[1] if len(args) > 1 else args[0]
        self.events.append(f"command {word}")
        self.argv.append(tuple(args))
        if word == "--list-stale":
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("".join(f"{name}\n" for name in STALE_NAMES), encoding="utf-8")
        return self.codes.get(word, 0)


def _ports(calls: Calls) -> LoopPorts:
    def session(prompt: str, cwd: Path, env: Mapping[str, str]) -> dict[str, float]:
        return {}

    def send(text: str) -> bool:
        return True

    def now() -> datetime:
        return datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

    return LoopPorts(command=calls.command, session=session, send=send, now=now)


class RecordingStore(BacklogStore):
    """A backlog file that records each close, and the batch phase saved at that moment."""

    def __init__(self, path: Path, calls: Calls, state: LoopState) -> None:
        super().__init__(path, "claude-safe", lock_wait_s=1.0)
        self._calls = calls
        self._state = state

    def close(self, entry_id: str) -> None:
        batch = self._state.load_batch()
        phase = batch.phase if batch else "no batch"
        self._calls.events.append(f"close {entry_id} phase={phase}")
        super().close(entry_id)


def _batch(**changes: Any) -> BatchState:
    base: dict[str, Any] = {
        "batch": "backlog-auto-1",
        "ids": (),
        "origins": (),
        "titles": (),
        "phase": BACKLOG_PHASE_LANDED,
        "replans": 0,
        "retries": 0,
        "resumes": 0,
        "started": "2026-12-25T10:00:00+00:00",
        "note": "",
    }
    base.update(changes)
    return BatchState(**base)


class FinishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tracked_mkdtemp())
        (self.repo / SYNC_SCRIPT).parent.mkdir(parents=True)
        (self.repo / SYNC_SCRIPT).write_text("#!/bin/sh\n", encoding="utf-8")
        self.state = LoopState(self.repo)
        self.calls = Calls()
        self.store = RecordingStore(self.repo / ".notes" / "backlog.md", self.calls, self.state)
        self.ids = (self._add("one"), self._add("two"))

    def _add(self, problem: str) -> str:
        return self.store.add("bug", problem, "tests pass").id

    def _open_ids(self) -> list[str]:
        return [entry.id for entry in self.store.entries(include_blocked=True)]

    def _update(self, reason: str = "") -> Callable[[], str]:
        def update() -> str:
            self.calls.events.append("update")
            return reason

        return update

    def _landed(self, batch: BatchState, update: Callable[[], str] | None = None, resume_max: int = 3):
        return finish_landed(batch, self.state, self.store, _ports(self.calls), self.repo, RELEASE, resume_max, update or self._update())

    def _reboot(self) -> BatchState:
        """A fresh LoopState and BacklogStore on the same files, as after a reboot; -> the batch read from disk."""
        self.state = LoopState(self.repo)
        self.store = RecordingStore(self.repo / ".notes" / "backlog.md", self.calls, self.state)
        batch = self.state.load_batch()
        if batch is None:
            raise AssertionError("no batch saved before the reboot")
        return batch

    def _unexamined_log(self) -> None:
        log = self.repo / ".work" / "backlog-auto-1" / "phases" / "99-finish" / "orch.jsonl"
        log.parent.mkdir(parents=True)
        event = {"ev": "report", "task": f"audit-exam-{self.ids[0]}", "unchecked": ["build: no compiler"], "unexamined": True}
        log.write_text(json.dumps(event) + "\n", encoding="utf-8")

    def test_a_landed_entry_nobody_could_examine_stays_blocked_in_the_backlog(self):
        self._unexamined_log()
        result = self._landed(_batch(ids=self.ids))
        reason = "landed, but nothing of it could be checked here: build: no compiler"
        self.assertEqual([(e.id, e.blocked) for e in self.store.entries(include_blocked=True)], [(self.ids[0], reason)])
        self.assertEqual(result.kept, ((self.ids[0], reason),))
        feedback = self.repo / ".work" / "backlog-auto-1" / "feedback"
        feedback.mkdir()
        (feedback / "entries.md").write_text("".join(f"- {i} 2026-12-30 [bug] x | done: y | from: p\n" for i in self.ids), encoding="utf-8")
        told = outcomes(feedback.parent, _batch(ids=self.ids), result)
        self.assertEqual([(o.status, o.reason) for o in told], [("blocked", reason), ("closed", "")])

    def test_a_landed_entry_whose_examiner_the_lead_skipped_stays_blocked_too(self):
        log = self.repo / ".work" / "backlog-auto-1" / "phases" / "99-finish" / "orch.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps({"ev": "skip", "task": f"audit-exam-{self.ids[0]}", "note": "no time"}) + "\n", encoding="utf-8")
        self._landed(_batch(ids=self.ids))
        ((kept, reason),) = [(e.id, e.blocked) for e in self.store.entries(include_blocked=True)]
        self.assertEqual(kept, self.ids[0])
        self.assertIn("not examined, the lead skipped its examiner: no time", str(reason))

    def test_order_is_update_sync_list_stale_save_then_close(self):
        result = self._landed(_batch(ids=self.ids))
        self.assertEqual(
            self.calls.events,
            [
                "update",
                "command --apply",
                "command --list-stale",
                f"close {self.ids[0]} phase=synced",
                f"close {self.ids[1]} phase=synced",
            ],
        )
        self.assertEqual(self.calls.argv[0], (*BACKLOG_SYNC_CMD.split(), RELEASE))
        self.assertEqual(self.calls.argv[1], (*BACKLOG_LIST_STALE_CMD.split(), RELEASE))
        self.assertEqual(result.phase, "synced")
        self.assertEqual(result.reason, "")
        self.assertEqual(result.ids, self.ids)
        self.assertEqual(self._open_ids(), [])

    def test_stale_names_come_back_on_exit_ten(self):
        self.calls.codes["--list-stale"] = BACKLOG_LIST_STALE_EXIT
        result = self._landed(_batch(ids=self.ids))
        self.assertEqual(result.stale, STALE_NAMES)
        self.assertEqual(result.reason, "")
        self.assertEqual(result.phase, "synced")

    def test_failed_update_keeps_landed_and_skips_sync(self):
        result = self._landed(_batch(ids=self.ids), update=self._update("release branch diverged"))
        self.assertEqual(result.phase, "landed")
        self.assertEqual(result.reason, "sync failed: update: release branch diverged")
        self.assertEqual(self.calls.events, ["update"])
        self.assertEqual(self._open_ids(), list(self.ids))

    def test_past_resume_max_update_failure_closes_and_says_sync_failed(self):
        result = self._landed(_batch(ids=self.ids, resumes=4), update=self._update("release branch diverged"), resume_max=3)
        self.assertEqual(result.phase, "synced")
        self.assertEqual(result.reason, "sync failed: update: release branch diverged")
        self.assertEqual(self.calls.events, ["update", f"close {self.ids[0]} phase=synced", f"close {self.ids[1]} phase=synced"])
        self.assertEqual(self._open_ids(), [])

    def test_failed_sync_keeps_landed_and_next_wake_tries_again(self):
        self.calls.codes["--apply"] = 1
        result = self._landed(_batch(ids=self.ids))
        self.assertEqual(result.phase, "landed")
        self.assertIn("sync failed", result.reason)
        self.assertEqual(self._open_ids(), list(self.ids))
        self.calls.codes["--apply"] = 0
        again = self._landed(_batch(ids=self.ids, phase="landed"))
        self.assertEqual(again.phase, "synced")
        self.assertEqual(self._open_ids(), [])

    def test_stale_names_of_an_earlier_run_are_not_read_again(self):
        self.state.folder.mkdir(parents=True, exist_ok=True)
        (self.state.folder / BACKLOG_LIST_STALE_LOG_FILE).write_text("claude/old-run.md\n", encoding="utf-8")

        def appending(args, cwd, env, log):
            if "--list-stale" not in args:
                return 0
            with log.open("a", encoding="utf-8") as handle:
                handle.write("claude/new.md\n")
            return BACKLOG_LIST_STALE_EXIT

        self.calls.command = appending

        result = self._landed(_batch(ids=self.ids))

        self.assertEqual(result.stale, ("claude/new.md",))

    def test_failed_list_stale_keeps_landed(self):
        self.calls.codes["--list-stale"] = 2
        result = self._landed(_batch(ids=self.ids))
        self.assertEqual(result.phase, "landed")
        self.assertIn("list-stale", result.reason)
        self.assertEqual(self._open_ids(), list(self.ids))

    def test_past_resume_max_closes_ids_and_says_sync_failed(self):
        self.calls.codes["--apply"] = 1
        result = self._landed(_batch(ids=self.ids, resumes=4), resume_max=3)
        self.assertEqual(result.phase, "synced")
        self.assertIn("sync failed", result.reason)
        self.assertEqual(result.ids, self.ids)
        self.assertEqual(self._open_ids(), [])

    def test_id_already_gone_is_no_error_and_new_entry_stays_open(self):
        gone = self._add("gone already")
        self.store.close(gone)
        late = self._add("added during the batch")
        result = self._landed(_batch(ids=(gone, *self.ids)))
        self.assertEqual(result.ids, self.ids)
        self.assertEqual(self._open_ids(), [late])

    def test_no_sync_script_skips_sync_and_says_so(self):
        (self.repo / SYNC_SCRIPT).unlink()
        result = self._landed(_batch(ids=self.ids))
        self.assertEqual(self.calls.events, ["update", *[f"close {i} phase=synced" for i in self.ids]])
        self.assertEqual(result.phase, "synced")
        self.assertIn("sync skipped", result.note)

    def test_repeat_after_reboot_same_end_state(self):
        self._landed(_batch(ids=self.ids))
        first = self._open_ids()
        batch = self._reboot()
        again = self._landed(batch)
        self.assertEqual(self._open_ids(), first)
        self.assertEqual(again.phase, "synced")
        self.assertEqual(again.ids, ())

    def test_given_up_blocks_every_id_then_parks(self):
        calls: list[str] = []

        def park() -> str:
            calls.append("park")
            return ""

        result = finish_given_up(_batch(ids=self.ids, phase="giving_up", note="gate red twice"), self.state, self.store, self.repo, park)
        self.assertEqual(calls, ["park"])
        self.assertEqual(result.reason, "")
        self.assertEqual(result.ids, self.ids)
        blocked = {e.id: e.blocked for e in self.store.entries(include_blocked=True)}
        self.assertEqual(blocked, {self.ids[0]: "gate red twice", self.ids[1]: "gate red twice"})

    def test_park_reason_keeps_ids_blocked(self):
        result = finish_given_up(_batch(ids=self.ids, phase="giving_up", note="gate red"), self.state, self.store, self.repo, lambda: "switch refused")
        self.assertEqual(result.reason, "switch refused")
        self.assertEqual(self.store.entries(), [])
        self.assertEqual(len(self.store.entries(include_blocked=True)), 2)

    def test_manual_check_with_field_separator_blocks_instead_of_raising(self):
        note = "MANUAL: check that ps | grep x shows nothing"
        result = finish_given_up(_batch(ids=self.ids, phase="giving_up", note=note), self.state, self.store, self.repo, lambda: "")
        self.assertEqual(result.reason, "")
        self.assertEqual(result.ids, self.ids)
        blocked = {e.id: e.blocked for e in self.store.entries(include_blocked=True)}
        self.assertEqual(blocked, {self.ids[0]: "MANUAL: check that ps / grep x shows nothing", self.ids[1]: "MANUAL: check that ps / grep x shows nothing"})

    def test_given_up_repeat_after_reboot_same_end_state(self):
        finish_given_up(_batch(ids=self.ids, phase="giving_up", note="gate red"), self.state, self.store, self.repo, lambda: "")
        first = [(e.id, e.blocked) for e in self.store.entries(include_blocked=True)]
        batch = self._reboot()
        again = finish_given_up(batch, self.state, self.store, self.repo, lambda: "")
        self.assertEqual([(e.id, e.blocked) for e in self.store.entries(include_blocked=True)], first)
        self.assertEqual(again.reason, "")
        self.assertEqual(again.ids, self.ids)
