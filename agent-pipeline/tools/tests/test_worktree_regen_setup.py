import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import util, worktree_merge, worktree_setup
from pipeline.configuration import EV_SETUP, METRICS_LOG, WORK_DIR
from tests.support.tmpdirs import tracked_tmpdir

SETUP_FOR = "setup-probe"  # task name the setup events are tagged with


class SetupEventTest(unittest.TestCase):
    """_run_setup logs one EV_SETUP metrics line per command with its exit code and seconds, read from an injected clock."""

    def setUp(self):
        self.main = tracked_tmpdir()
        self.a_dir = self.main.name
        self.root = tracked_tmpdir()
        self.addCleanup(self.root.cleanup)
        self.addCleanup(self.main.cleanup)

    def events(self):
        return [r for r in util.read_jsonl(os.path.join(self.a_dir, WORK_DIR, "s", METRICS_LOG)) if r.get("ev") == EV_SETUP]

    def test_each_command_logs_seconds(self):
        ticks = iter([0.0, 1.5, 1.5, 4.0])  # start/end of command 1, start/end of command 2
        cfg = {"worktree_setup": ["true", "true"], "worktree_setup_timeout": 30}
        worktree_setup.run_setup(self.a_dir, "s", SETUP_FOR, self.root.name, cfg, clock=lambda: next(ticks))
        evs = self.events()
        self.assertEqual([e["seconds"] for e in evs], [1.5, 2.5])
        self.assertEqual([e["rc"] for e in evs], [0, 0])
        self.assertEqual({e["for"] for e in evs}, {SETUP_FOR})
        self.assertNotIn("task", evs[0])

    def test_failing_command_is_logged_then_raises(self):
        ticks = iter([0.0, 0.5])
        cfg = {"worktree_setup": ["exit 3"], "worktree_setup_timeout": 30}
        with mock.patch.object(worktree_merge, "remove") as remove, self.assertRaises(RuntimeError):
            worktree_setup.run_setup(self.a_dir, "s", SETUP_FOR, self.root.name, cfg, clock=lambda: next(ticks))
        remove.assert_called_once()
        self.assertEqual([(e["rc"], e["seconds"]) for e in self.events()], [(3, 0.5)])


if __name__ == "__main__":
    unittest.main()
