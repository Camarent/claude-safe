"""The usage-limit wait is outside the step timeouts (C3).
A session's timeout restarts for each run after a limit wait, and a PR poll treats a long sleep as a pause, so a 3 hour wait does not use up a 30 minute step."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, pr_wait
from pipeline import session as session_mod

NOTICE = "You've hit your 5-hour limit · resets 8pm (UTC)"
STEP_TIMEOUT_S = 1800.0
WAIT_S = 3 * 3600.0


class FakeClock:
    """Fake wall clock: sleep advances it, so no real time passes."""

    def __init__(self):
        self.t = 0.0
        self.slices = []

    def now(self):
        return self.t

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.slices.append(s)
        self.t += s


class LimitAfterTheReportTest(unittest.TestCase):
    def test_a_limit_after_a_finished_report_runs_nothing_again(self):
        with tempfile.TemporaryDirectory() as d:
            done = os.path.join(d, "report-a1.md")
            for report, runs in (("VERDICT: DONE\n", 1), ("", 2)):
                with open(done, "w", encoding="utf-8") as f:
                    f.write(report)
                clock = FakeClock()
                answers = iter([{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 1}])
                with (
                    mock.patch.object(claude, "run_claude", side_effect=lambda *_a, _answers=answers, **_kw: next(_answers)) as run,
                    mock.patch.object(
                        claude, "limit_wait", side_effect=lambda res, _now=None: claude.LimitWait(5.0, True) if res["result"] == NOTICE else None
                    ),
                    mock.patch.object(claude, "usage", return_value={"turns": 1}),
                    mock.patch.object(claude, "guard_rows", return_value=[]),
                ):
                    session_mod.session(["claude", "-p", "x"], d, STEP_TIMEOUT_S, done_file=done, sleep=clock.sleep, now=clock.now)
                self.assertEqual(run.call_count, runs, report)


class LimitWaitIsOutsideStepTimeoutTest(unittest.TestCase):
    def test_timeout_of_the_run_after_a_three_hour_wait_is_the_full_step_timeout(self):
        # C3: the clock of the step timeout is advanced only by non-wait time: the run after the wait gets the whole 1800 s again
        clock = FakeClock()
        results = [{"result": NOTICE, "is_error": True}, {"result": "ok", "num_turns": 10}]
        timeouts = []

        def fake_run(_args, _cwd, timeout, **_kw):
            timeouts.append(timeout)
            clock.sleep(600.0)  # a 10 minute step after the wait
            return results.pop(0)

        with (
            mock.patch.object(claude, "run_claude", side_effect=fake_run),
            mock.patch.object(claude, "limit_wait", side_effect=lambda res, _now=None: claude.LimitWait(WAIT_S, True) if res.get("result") == NOTICE else None),
            mock.patch.object(session_mod, "LIMIT_RECHECK_S", 900),
            mock.patch.object(session_mod, "LIMIT_WAIT_MAX_S", 10**6),
            mock.patch.object(claude, "usage", return_value={"turns": 10}),
            mock.patch.object(claude, "guard_rows", return_value=[]),
        ):
            session_mod.session(["-p", "x"], ".", STEP_TIMEOUT_S, sleep=clock.sleep, now=clock.now)
        self.assertEqual(timeouts, [STEP_TIMEOUT_S, STEP_TIMEOUT_S])
        self.assertGreaterEqual(clock.t, WAIT_S)

    def test_poll_pause_of_a_three_hour_sleep_does_not_use_up_the_limit(self):
        # C3: a usage-limit pause inside a PR poll moves the deadline; the limit counts only the non-pause time
        clock = FakeClock()
        pause_done: list[bool] = []

        def sleep(s):
            if not pause_done:
                pause_done.append(True)
                clock.t += WAIT_S  # the pause: the process was stopped for three hours
                return
            clock.t += s

        clock.sleep = sleep
        with mock.patch.object(pr_wait, "_say"):
            got = pr_wait.poll(lambda: None, STEP_TIMEOUT_S, clock=clock, what="ci")
        self.assertIsNone(got)
        # the poll ends at the first read past the deadline: at most one poll slice short of the limit
        self.assertGreaterEqual(clock.t - WAIT_S, STEP_TIMEOUT_S - pr_wait.CI_POLL_S)


if __name__ == "__main__":
    unittest.main()
