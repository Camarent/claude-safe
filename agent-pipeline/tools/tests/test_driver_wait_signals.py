"""A stop signal during the usage-limit wait ends the driver cleanly (C2).
The wait itself is interruptible: SIGTERM and SIGINT during the sleep reach kill_on_signal and exit 143 / 130 with no traceback.
The wait's place outside the step timeouts (C3) is pinned in test_limit_wait."""

import os
import signal
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, claude_proc
from pipeline import session as session_mod

NOTICE = "You've hit your 5-hour limit · resets 8pm (UTC)"
STEP_TIMEOUT_S = 1800.0
WAIT_S = 3 * 3600.0


class WaitSignalTest(unittest.TestCase):
    def signal_during_wait(self, signum):
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}]

        def signal_on_sleep(_s):
            os.kill(os.getpid(), signum)

        with (
            mock.patch.object(claude, "run_claude", side_effect=results) as run,
            mock.patch.object(claude, "limit_wait", return_value=claude.LimitWait(WAIT_S, True)),
            mock.patch.object(claude, "tool_setting", return_value=900),
            mock.patch.object(claude.subprocess, "run", side_effect=AssertionError("real git")),
            mock.patch.object(claude.time, "sleep", side_effect=AssertionError("real sleep")),
            mock.patch.object(claude_proc, "kill_all") as kill_all,
            claude.kill_on_signal(),
            self.assertRaises(SystemExit) as cm,
        ):
            session_mod.session(["-p", "x"], ".", STEP_TIMEOUT_S, sleep=signal_on_sleep, now=lambda: 0.0)
        self.assertEqual(run.call_count, 1)
        kill_all.assert_called_once_with()
        self.assertFalse(claude_proc.STOPPING)
        return cm.exception.code

    def test_sigterm_during_the_wait_exits_143(self):
        self.assertEqual(self.signal_during_wait(signal.SIGTERM), 143)

    def test_sigint_during_the_wait_exits_130(self):
        self.assertEqual(self.signal_during_wait(signal.SIGINT), 130)


if __name__ == "__main__":
    unittest.main()
