"""Whether a stuck reminder follows a blocked run: the project is watched by an installed loop that woke lately and sends, and the reminder counts the stop."""

import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import backlog_timer
from pipeline.backlog_merged import never_merged
from pipeline.backlog_state import LoopState
from pipeline.configuration import BLOCKED_FILE, WORK_DIR
from pipeline.configuration.backlog_loop import BACKLOG_SENDER_NONE, BACKLOG_SENDER_TELEGRAM, BACKLOG_WATCH_FRESH_HOURS
from pipeline.reminder_watch import reminder_comes
from pipeline.stuck_reminder import StuckPorts, remind


class ReminderWatchTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.units = self.root / "units"
        self.loop = self._project("loop")
        self.other = self._project("other")
        self.now = datetime.now(UTC)

    def _project(self, name: str) -> Path:
        folder = self.root / name
        (folder / ".git").mkdir(parents=True)
        stage = folder / WORK_DIR / "feat"
        stage.mkdir(parents=True)
        (stage / BLOCKED_FILE).write_text("the block\n", encoding="utf-8")
        return folder

    def _install(self) -> None:
        ports = backlog_timer.TimerPorts(units_dir=self.units, has_systemctl=True, systemctl=lambda _args: (0, ""), linger=lambda: True)
        backlog_timer.install(ports, Path("/tools/loop.py"), [self.loop], "", ())

    def _wake(self) -> None:
        """One real reminder pass of the loop: it leaves its state file."""
        remind(LoopState(self.loop), [], StuckPorts(now=lambda: self.now, send=lambda _text: True, driver_live=lambda _folder: False), 1)

    def _settings(self, **loop_cfg) -> None:
        (self.loop / "pipeline.json").write_text(json.dumps({"backlog_loop": loop_cfg}), encoding="utf-8")

    def _comes(self, folder: Path, stage: str = "feat", merged=never_merged, later_hours: float = 0) -> bool:
        return reminder_comes(folder, stage, self.units, self.now + timedelta(hours=later_hours), merged)

    def test_no_timer_or_no_wake_means_no_reminder(self):
        self._wake()
        self.assertFalse(self._comes(self.loop))  # no timer
        self._install()
        self.assertTrue(self._comes(self.loop))
        self.assertFalse(self._comes(self.loop, later_hours=BACKLOG_WATCH_FRESH_HOURS + 1))  # the timer stopped waking

    def test_a_timer_that_never_woke_means_no_reminder(self):
        self._install()
        self.assertFalse(self._comes(self.loop))

    def test_only_a_watched_project_gets_a_reminder(self):
        self._install()
        self._wake()
        self.assertFalse(self._comes(self.other))
        self._settings(sender=BACKLOG_SENDER_TELEGRAM, watch=[str(self.other)])
        self.assertTrue(self._comes(self.other))
        self.assertFalse(self._comes(self.loop))

    def test_a_loop_that_sends_nothing_does_not_count(self):
        self._install()
        self._wake()
        self._settings(sender=BACKLOG_SENDER_NONE)
        self.assertFalse(self._comes(self.loop))

    def test_a_block_the_reminder_leaves_out_gets_none(self):
        self._install()
        self._wake()
        self.assertFalse(self._comes(self.loop, merged=lambda _folder, _stage: True))
        (self.loop / WORK_DIR / "feat" / BLOCKED_FILE).unlink()  # a blocked exit that wrote no block file
        self.assertFalse(self._comes(self.loop))


if __name__ == "__main__":
    unittest.main()
