"""The usage-limit wait ends early when a probe call works (C1), keeps waiting to the reset time while it does not (C2),
stops through the driver's kill_on_signal path on a signal during the wait (C3), and hands the limit to the configured fallback without sleeping (C4).
The probe is wired at the composition root: routed_session.session passes claude.limit_probe to the claude session (C1 in production)."""

import os
import signal
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, claude_proc, providers, routed_session
from pipeline import session as session_mod

NOTICE = "You've hit your 5-hour limit · resets 8pm (UTC)"
SETTINGS = {"LIMIT_RECHECK_S": 900, "LIMIT_PROBE_TIMEOUT_S": 120, "LIMIT_PROBE_PROMPT": "Reply with the word ok."}


class FakeClock:
    """Fake wall clock: sleep advances it, so the wait loop sees time pass without a real sleep."""

    def __init__(self):
        self.t = 0.0
        self.slices = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slices.append(s)
        self.t += s


def limited_only_on_notice(res, _now=None):
    """Fake limit_wait: the notice is a known 2000 s wait; any other answer is no limit."""
    return claude.LimitWait(2000.0, True) if res.get("result") == NOTICE else None


class LimitProbeTest(unittest.TestCase):
    def run_session(self, results, clock, probe=None, on_limit=None, limit=None, recheck=900):
        limit = limit or claude.LimitWait(2000.0, True)
        with (
            mock.patch.object(claude, "run_claude", side_effect=results) as run,
            mock.patch.object(claude, "limit_wait", side_effect=[limit, None]),
            mock.patch.object(claude, "tool_setting", return_value=recheck),
            mock.patch.object(claude.subprocess, "run", side_effect=AssertionError("real git")),
            mock.patch.object(claude.time, "sleep", side_effect=AssertionError("real sleep")),
        ):
            u = session_mod.session(["-p", "x"], ".", 5, sleep=clock.sleep, now=clock.now, probe=probe, on_limit=on_limit)
        return u, run

    def test_probe_success_ends_the_wait_after_the_slice(self):
        # C1: the first slice ends the wait, the session runs again at once
        clock = FakeClock()
        probe = mock.Mock(return_value=True)
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}]
        u, run = self.run_session(results, clock, probe=probe)
        self.assertEqual(u["result"], "ok")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(clock.slices, [900.0])  # one slice, not the whole 2000 s wait
        probe.assert_called_once_with()

    def test_probe_runs_after_each_slice_until_it_answers(self):
        # C1: a probe that fails twice, then works, ends the wait after the third slice
        clock = FakeClock()
        probe = mock.Mock(side_effect=[False, False, True])
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}]
        u, _ = self.run_session(results, clock, probe=probe)
        self.assertEqual(u["result"], "ok")
        self.assertEqual(clock.slices, [900.0, 900.0, 200.0])  # the third slice is the last 200 s of the wait
        self.assertEqual(probe.call_count, 3)

    def test_probe_still_limited_waits_to_the_reset_time(self):
        # C2: a probe that keeps failing does not end the wait; the wait runs to the known reset time
        clock = FakeClock()
        probe = mock.Mock(return_value=False)
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}]
        u, _ = self.run_session(results, clock, probe=probe)
        self.assertEqual(u["result"], "ok")
        self.assertEqual(clock.slices, [900.0, 900.0, 200.0])
        self.assertEqual(clock.t, 2000.0)
        self.assertEqual(probe.call_count, 3)

    def test_no_probe_keeps_the_plain_wait(self):
        # C1 default: with no probe the wait is the same slices as before
        clock = FakeClock()
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}]
        self.run_session(results, clock)
        self.assertEqual(clock.slices, [900.0, 900.0, 200.0])

    def test_signal_during_the_wait_stops_through_kill_on_signal(self):
        # C3: SIGTERM during the wait reaches the real driver stop path (claude.kill_on_signal: SystemExit 128 + signal), no retry, no traceback
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}]

        def sigterm_on_sleep(_s):
            os.kill(os.getpid(), signal.SIGTERM)

        with (
            mock.patch.object(claude, "run_claude", side_effect=results) as run,
            mock.patch.object(claude, "limit_wait", return_value=claude.LimitWait(2000.0, True)),
            mock.patch.object(claude, "tool_setting", return_value=900),
            mock.patch.object(claude.subprocess, "run", side_effect=AssertionError("real git")),
            mock.patch.object(claude.time, "sleep", side_effect=AssertionError("real sleep")),
            claude.kill_on_signal(),
            self.assertRaises(SystemExit) as cm,
        ):
            session_mod.session(["-p", "x"], ".", 5, sleep=sigterm_on_sleep, now=FakeClock().now)
        self.assertEqual(cm.exception.code, 128 + signal.SIGTERM)
        self.assertEqual(run.call_count, 1)
        self.assertFalse(claude_proc.STOPPING)

    def test_configured_fallback_answers_the_limit_without_sleeping(self):
        # C4: when the on_limit hook (the fallback route) returns an answer, no slice is slept and no probe runs
        clock = FakeClock()
        probe = mock.Mock(return_value=False)
        fallback = {"result": "from fallback", "turns": 1}
        u, run = self.run_session([{"result": NOTICE, "is_error": True}], clock, probe=probe, on_limit=lambda _res: fallback)
        self.assertEqual(u, fallback)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(clock.slices, [])
        probe.assert_not_called()


class LimitProbeFunctionTest(unittest.TestCase):
    def probe_answers(self, res):
        with (
            mock.patch.object(claude, "run_claude", return_value=res) as run,
            mock.patch.object(claude, "tool_setting", side_effect=SETTINGS.__getitem__),
        ):
            answer = claude.limit_probe("/somewhere")()
        return answer, run

    def test_answering_claude_is_a_working_probe(self):
        answer, run = self.probe_answers({"result": "ok", "num_turns": 1})
        self.assertTrue(answer)
        self.assertEqual(run.call_args.args[1:], ("/somewhere", 120))

    def test_usage_limit_notice_is_not_a_working_probe(self):
        answer, _ = self.probe_answers({"result": NOTICE, "is_error": True})
        self.assertFalse(answer)

    def test_stopped_or_failed_probe_is_not_a_working_probe(self):
        answer, _ = self.probe_answers({"result": "wave: driver stopping", "is_error": True, "stopped": True})
        self.assertFalse(answer)


class RoutedProbeWiringTest(unittest.TestCase):
    def test_routed_session_injects_the_probe_into_the_claude_wait(self):
        # C1 in production: the routed session (the composition root's session) ends the wait when the probe answers
        clock = FakeClock()
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}, {"result": "ok", "num_turns": 1}]
        with (
            mock.patch.object(claude, "run_claude", side_effect=results) as run,
            mock.patch.object(claude, "limit_wait", side_effect=limited_only_on_notice),
            mock.patch.object(claude, "tool_setting", side_effect=SETTINGS.__getitem__),
            mock.patch.object(providers, "fallback_route", return_value=None),
            mock.patch.object(claude.subprocess, "run", side_effect=AssertionError("real git")),
            mock.patch.object(claude.time, "sleep", side_effect=AssertionError("real sleep")),
        ):
            u = routed_session.session(["-p", "x"], ".", 5, sleep=clock.sleep, now=clock.now)
        self.assertEqual(u["result"], "ok")
        self.assertEqual(clock.slices, [900.0])  # the probe (call 2) answered after one slice; call 3 is the session again
        self.assertEqual(run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
