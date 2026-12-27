import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import driver
from pipeline.configuration import EV_SESSION_END

DISPATCH = {"id": "r1", "agent": "dev", "model": "haiku", "prompt": "p", "task": "task-1"}


class SessionEndEventTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.t = os.path.realpath(td.name)
        self.w = os.path.join(self.t, ".work", "s")
        os.makedirs(self.w)
        self.log = os.path.join(self.w, "orch.jsonl")
        open(self.log, "w", encoding="utf-8").close()  # the stage log exists before any dispatch, as after orch next

    def session_end_events(self, usage):
        """Run one dev dispatch whose session returns USAGE with no report; -> the session_end events of the stage log."""
        c = SimpleNamespace(dir=self.t, stage="s", w=self.w, log=self.log)
        with (
            unittest.mock.patch.object(driver, "_dev_session", lambda c, d, f, args, workers=None: usage),
            unittest.mock.patch.object(driver, "orch", lambda *a: {}),
        ):
            driver.run_one(c, dict(DISPATCH))
        with open(self.log, encoding="utf-8") as f:
            events = [json.loads(line) for line in f if line.strip()]
        return [e for e in events if e["ev"] == EV_SESSION_END]

    def test_driver_stop_logs_driver_stopped(self):
        events = self.session_end_events({"stopped": True, "error": True, "result": "wave: driver stopped, session killed"})
        self.assertEqual([(e["id"], e["reason"]) for e in events], [("r1", "driver stopped")])

    def test_wall_cap_logs_wall_cap(self):
        events = self.session_end_events({"error": True, "result": "wave: session timeout"})
        self.assertEqual([e["reason"] for e in events], ["wall cap"])

    def test_turn_cap_logs_the_cap_value(self):
        events = self.session_end_events({"error": True, "cap_hit": True, "turn_cap": 40, "result": "wave: claude rc=0: max turns"})
        self.assertEqual([e["reason"] for e in events], ["turn cap 40"])

    def test_claude_exit_code_logs_the_code(self):
        events = self.session_end_events({"error": True, "result": "wave: claude rc=3: boom"})
        self.assertEqual([e["reason"] for e in events], ["exit code 3"])

    def test_negative_exit_code_is_kept(self):
        events = self.session_end_events({"error": True, "result": "wave: claude rc=-9: killed"})
        self.assertEqual([e["reason"] for e in events], ["exit code -9"])

    def test_vibe_limit_stop_is_reported_not_taken_for_a_driver_stop(self):
        # a vibe run that hit its own limit carries the reason text in `stopped`; only True means the driver is stopping
        calls = []
        usage = {"provider": "vibe", "stopped": "time_limit", "error": "", "result": "partial"}
        c = SimpleNamespace(dir=self.t, stage="s", w=self.w, log=self.log)
        with (
            unittest.mock.patch.object(driver, "_dev_session", lambda c, d, f, args, workers=None: usage),
            unittest.mock.patch.object(driver, "orch", lambda *a: calls.append(a) or {}),
        ):
            driver.run_one(c, dict(DISPATCH))
        self.assertEqual([(a[0], a[-1]) for a in calls], [("report", "r1")])
        with open(self.log, encoding="utf-8") as f:
            self.assertNotIn(EV_SESSION_END, f.read())

    def test_session_without_error_logs_nothing(self):
        self.assertEqual(self.session_end_events({"error": False, "result": "done"}), [])


if __name__ == "__main__":
    unittest.main()
