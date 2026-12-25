"""The loop state files: the open batch, the pause flag, the loop lock, the history, the last skip reason, the outbox, and the ports bundle."""

import dataclasses
import json
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_state import BacklogStateError, BatchState, HistoryRow, LoopState
from pipeline.configuration import BACKLOG_LOOP_BATCH_FILE, BACKLOG_LOOP_STATE_DIR, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp


def _batch(**changes: Any) -> BatchState:
    base: dict[str, Any] = {
        "batch": "backlog-auto-1",
        "ids": ("L1", "L2"),
        "origins": ("cli", "telegram"),
        "titles": ("fix parser", "add docs"),
        "phase": "planned",
        "replans": 0,
        "retries": 1,
        "resumes": 0,
        "started": "2026-12-25T10:00:00+00:00",
        "note": "first try",
    }
    base.update(changes)
    return BatchState(**base)


def _state() -> LoopState:
    return LoopState(Path(tracked_mkdtemp()))


class BatchStateTest(unittest.TestCase):
    def test_save_then_load_is_equal(self):
        state = _state()
        batch = _batch()
        state.save_batch(batch)
        self.assertEqual(state.load_batch(), batch)

    def test_save_writes_the_batch_file_under_the_state_folder(self):
        state = _state()
        state.save_batch(_batch())
        path = state.repo / WORK_DIR / BACKLOG_LOOP_STATE_DIR / BACKLOG_LOOP_BATCH_FILE
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["batch"], "backlog-auto-1")

    def test_missing_file_loads_as_none(self):
        self.assertIsNone(_state().load_batch())

    def test_drop_removes_the_batch_and_is_safe_to_repeat(self):
        state = _state()
        state.save_batch(_batch())
        state.drop_batch()
        state.drop_batch()
        self.assertIsNone(state.load_batch())

    def test_damaged_json_raises_and_names_the_file(self):
        state = _state()
        state.save_batch(_batch())
        path = state.folder / BACKLOG_LOOP_BATCH_FILE
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(BacklogStateError) as ctx:
            state.load_batch()
        self.assertIn(str(path), str(ctx.exception))

    def test_other_version_raises_and_names_the_file(self):
        state = _state()
        state.save_batch(_batch())
        path = state.folder / BACKLOG_LOOP_BATCH_FILE
        data = json.loads(path.read_text(encoding="utf-8"))
        data["version"] = 2
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(BacklogStateError) as ctx:
            state.load_batch()
        self.assertIn(str(path), str(ctx.exception))


class PauseTest(unittest.TestCase):
    def test_pause_and_resume_set_and_remove_the_flag(self):
        state = _state()
        self.assertFalse(state.is_paused())
        state.pause()
        self.assertTrue(state.is_paused())
        state.resume()
        self.assertFalse(state.is_paused())

    def test_pause_and_resume_are_safe_to_repeat(self):
        state = _state()
        state.pause()
        state.pause()
        self.assertTrue(state.is_paused())
        state.resume()
        state.resume()
        self.assertFalse(state.is_paused())


class LockTest(unittest.TestCase):
    def test_second_taker_gets_false_until_the_first_gives_back(self):
        first = _state()
        second = LoopState(first.repo)
        self.assertTrue(first.take_lock())
        self.addCleanup(first.give_lock)
        self.assertFalse(second.take_lock())
        first.give_lock()
        self.assertTrue(second.take_lock())
        self.addCleanup(second.give_lock)


class HistoryTest(unittest.TestCase):
    def test_rows_read_back_in_append_order(self):
        state = _state()
        rows = [
            HistoryRow(batch="b1", result="synced", ids=("L1",), self_fed=0, cost=1.5, chain_cost=1.5),
            HistoryRow(batch="b2", result="giving_up", ids=("L2", "L3"), self_fed=2, cost=0.25, chain_cost=1.75),
        ]
        for row in rows:
            state.append_history(row)
        self.assertEqual(state.read_history(), rows)

    def test_no_history_reads_as_empty(self):
        self.assertEqual(_state().read_history(), [])


class LastSkipTest(unittest.TestCase):
    def test_save_read_and_clear(self):
        state = _state()
        self.assertIsNone(state.read_last_skip())
        state.save_last_skip("dirty checkout")
        self.assertEqual(state.read_last_skip(), "dirty checkout")
        state.clear_last_skip()
        self.assertIsNone(state.read_last_skip())


class OutboxTest(unittest.TestCase):
    def test_save_read_and_clear_keep_order(self):
        state = _state()
        self.assertEqual(state.read_outbox(), [])
        state.save_outbox(["first line", "second\nline"])
        self.assertEqual(state.read_outbox(), ["first line", "second\nline"])
        state.clear_outbox()
        self.assertEqual(state.read_outbox(), [])


class AtomicWriteTest(unittest.TestCase):
    def test_failed_batch_write_keeps_the_old_batch(self):
        state = _state()
        old = _batch()
        state.save_batch(old)
        with mock.patch("pipeline.util.os.fsync", autospec=True, side_effect=OSError("disk full")), self.assertRaises(OSError):
            state.save_batch(_batch(phase="landed"))
        self.assertEqual(state.load_batch(), old)
        self.assertEqual(sorted(p.name for p in state.folder.iterdir()), [BACKLOG_LOOP_BATCH_FILE])

    def test_failed_outbox_write_keeps_the_old_outbox(self):
        state = _state()
        state.save_outbox(["kept"])
        with mock.patch("pipeline.util.os.fsync", autospec=True, side_effect=OSError("disk full")), self.assertRaises(OSError):
            state.save_outbox(["lost", "too"])
        self.assertEqual(state.read_outbox(), ["kept"])

    def test_failed_last_skip_write_keeps_the_old_reason(self):
        state = _state()
        state.save_last_skip("old reason")
        with mock.patch("pipeline.util.os.fsync", autospec=True, side_effect=OSError("disk full")), self.assertRaises(OSError):
            state.save_last_skip("new reason")
        self.assertEqual(state.read_last_skip(), "old reason")


class LoopPortsTest(unittest.TestCase):
    def test_fields_have_no_defaults(self):
        for field in dataclasses.fields(LoopPorts):
            with self.subTest(field=field.name):
                self.assertIs(field.default, dataclasses.MISSING)
                self.assertIs(field.default_factory, dataclasses.MISSING)

    def test_missing_field_is_refused(self):
        ports: dict[str, Any] = {
            "command": lambda *a: 0,
            "session": lambda p, c: {},
            "send": lambda t: True,
        }
        with self.assertRaises(TypeError):
            LoopPorts(**ports)

    def test_bundle_holds_the_four_ports(self):
        now = datetime(2026, 12, 25, tzinfo=UTC)
        ports = LoopPorts(
            command=lambda args, cwd, env, log_path: 0,
            session=lambda prompt, cwd, env: {"input": 1.0},
            send=lambda text: True,
            now=lambda: now,
        )
        self.assertEqual(ports.command(["true"], Path("."), None, Path("log")), 0)
        self.assertEqual(ports.session("p", Path("."), {}), {"input": 1.0})
        self.assertTrue(ports.send("hi"))
        self.assertEqual(ports.now(), now)


if __name__ == "__main__":
    unittest.main()
