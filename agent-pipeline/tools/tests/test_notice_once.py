"""The start notice of a run is sent once: a state file in the run folder marks a started run, a relaunch after a non-zero exit sends no second start, and an exit 0 clears the file so the next run sends again."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)

from pipeline import run_notice
from pipeline.configuration import RUN_NOTICE_FILE

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
RUN_NAME = "F"


class _Sent:
    """A fake sender: records every text; raises when ERROR is set, returns OK otherwise."""

    def __init__(self, error: Exception | None = None, ok: bool = True) -> None:
        self.texts: list[str] = []
        self.error = error
        self.ok = ok

    def __call__(self, text: str) -> bool:
        if self.error is not None:
            raise self.error
        self.texts.append(text)
        return self.ok


class StartOnceTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = os.path.join(tmp.name, "proj")
        self.folder = Path(self.project, ".work", RUN_NAME)
        self.folder.mkdir(parents=True)
        self.state = self.folder / RUN_NOTICE_FILE
        self.sender = _Sent()

    def drive(self, run=lambda: 1, sender: _Sent | None = None) -> int:
        """One driver run with a fresh process environment, as a relaunch is."""
        return run_notice.driver_run(
            ["run", RUN_NAME, "--dir", self.project],
            {},
            run,
            lambda _work: sender or self.sender,
            lambda: T0,
            cost_of=lambda _path: 0.0,
        )

    def test_started_run_writes_state_file_after_start_sent(self):
        self.drive(run=lambda: 1)
        self.assertEqual(len(self.sender.texts), 1)
        self.assertIn("started", json.loads(self.state.read_text(encoding="utf-8")))

    def test_relaunch_after_nonzero_exit_sends_no_second_start(self):
        self.drive(run=lambda: 1)
        self.drive(run=lambda: 1)
        self.assertEqual(len(self.sender.texts), 1)

    def test_exit_zero_removes_state_file_so_next_run_sends_again(self):
        self.drive(run=lambda: 0)
        self.assertFalse(self.state.exists())
        self.drive(run=lambda: 0)
        self.assertEqual(len(self.sender.texts), 4)  # two starts and two ends

    def test_failed_send_writes_no_state_file_so_relaunch_sends(self):
        failing = _Sent(ok=False)
        self.drive(run=lambda: 1, sender=failing)
        self.assertFalse(self.state.exists())
        self.drive(run=lambda: 1)
        self.assertEqual(len(self.sender.texts), 1)

    def test_raised_send_writes_no_state_file(self):
        self.drive(run=lambda: 1, sender=_Sent(error=OSError("down")))
        self.assertFalse(self.state.exists())

    def test_corrupt_state_file_counts_as_started_and_logs_class(self):
        self.state.write_text("{not json", encoding="utf-8")
        with self.assertLogs(run_notice.logger, level="ERROR") as logs:
            self.drive(run=lambda: 1)
        self.assertEqual(self.sender.texts, [])
        self.assertIn("JSONDecodeError", logs.output[0])

    def test_missing_work_folder_is_not_created_at_start(self):
        shutil.rmtree(self.folder)
        self.drive(run=lambda: 1)
        self.assertFalse(self.folder.exists())
        self.assertEqual(len(self.sender.texts), 1)

    def test_work_folder_created_by_nonzero_run_gets_state_file(self):
        shutil.rmtree(self.folder)

        def run_creating_folder() -> int:
            self.folder.mkdir(parents=True)
            return 1

        self.drive(run=run_creating_folder)
        self.assertTrue(self.state.exists())
        self.drive(run=lambda: 1)
        self.assertEqual(len(self.sender.texts), 1)


if __name__ == "__main__":
    unittest.main()
