"""The report of a script step keeps the BLOCKED reason of pr-ready even after many poll lines on stderr.

The process boundary is a fake Popen: its stdout is the VERDICT text, its stderr the progress lines of the poll. No real process, no sleep.
"""

import os
import sys
import unittest
import unittest.mock as mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import driver, driver_script, verdicts
from pipeline.configuration import BLOCKED, SCRIPT, SCRIPT_OUTPUT_MAX

POLL_LINES = 100
REASON = "checks of b not finished after 3600s; still running: ci"
RED_CI = "CI red on b at sha: unit-tests"

SCRIPT_LIMIT_S = 60.0  # explicit limit and heartbeat: the tool settings read the project config, whose git calls would run through the mocked Popen
HEARTBEAT_S = 30.0


class FakePopen:
    """The one process of a script step: communicate() returns the scripted stdout and stderr at once."""

    def __init__(self, stdout, stderr, args):
        self.stdout = stdout
        self.stderr = stderr
        self.args = args
        self.returncode = 1

    def communicate(self, *_waits, **_options):
        return self.stdout, self.stderr


def _poll_lines(count):
    return "".join(f"checks of b: attempt {n}, state pending, elapsed {n * 60}s\n" for n in range(1, count + 1))


class BlockedReasonSurvivesPollLines(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(driver_script, "HEARTBEAT_S", HEARTBEAT_S)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_blocked_step(self, poll_count):
        stdout = f"VERDICT: BLOCKED\n{REASON}\n"

        def fake_popen(args, **_options):
            return FakePopen(stdout, _poll_lines(poll_count), args)

        with mock.patch.object(driver.subprocess, "Popen", side_effect=fake_popen):
            return driver.run_script(f"{driver.SCRIPT_PREFIX}pr_steps.py ready", ".", timeout=SCRIPT_LIMIT_S)

    def test_blocked_reason_is_in_the_report_after_100_poll_lines(self):
        self.assertGreater(POLL_LINES * len("checks of b: attempt 100, state pending, elapsed 6000s\n"), SCRIPT_OUTPUT_MAX)
        r = self.run_blocked_step(POLL_LINES)
        self.assertIn(REASON, r["result"])

    def test_the_report_starts_with_the_verdict_line(self):
        r = self.run_blocked_step(POLL_LINES)
        self.assertTrue(r["result"].startswith("VERDICT: BLOCKED\n"))

    def test_the_report_stays_within_the_output_limit(self):
        r = self.run_blocked_step(POLL_LINES)
        self.assertLessEqual(len(r["result"]), SCRIPT_OUTPUT_MAX)

    def test_stdout_without_a_verdict_line_keeps_its_first_line(self):
        def fake_popen(args, **_options):
            return FakePopen("A\nB\n", "x" * 5000, args)

        with mock.patch.object(driver.subprocess, "Popen", side_effect=fake_popen):
            r = driver.run_script(f"{driver.SCRIPT_PREFIX}pr_steps.py ready", ".", timeout=SCRIPT_LIMIT_S)
        self.assertIn("A\nB\n", r["result"])
        self.assertLessEqual(len(r["result"]), SCRIPT_OUTPUT_MAX)

    def test_a_verdict_line_longer_than_the_limit_is_cut_to_fit(self):
        def fake_popen(args, **_options):
            return FakePopen("VERDICT: BLOCKED " + "x" * (SCRIPT_OUTPUT_MAX + 100), "", args)

        with mock.patch.object(driver.subprocess, "Popen", side_effect=fake_popen):
            r = driver.run_script(f"{driver.SCRIPT_PREFIX}pr_steps.py ready", ".", timeout=SCRIPT_LIMIT_S)
        self.assertLessEqual(len(r["result"]), SCRIPT_OUTPUT_MAX)

    def run_stdout(self, stdout):
        with mock.patch.object(driver.subprocess, "Popen", side_effect=lambda args, **_options: FakePopen(stdout, _poll_lines(POLL_LINES), args)):
            return driver.run_script(f"{driver.SCRIPT_PREFIX}pr_steps.py ready", ".", timeout=SCRIPT_LIMIT_S)["result"]

    def test_the_reason_line_with_the_red_check_survives_a_long_log_tail(self):
        text = self.run_stdout(f"VERDICT: BLOCKED\n{RED_CI}\n" + "| log line\n" * SCRIPT_OUTPUT_MAX)
        self.assertTrue(text.startswith(f"VERDICT: BLOCKED\n{RED_CI}\n"), text[:200])
        self.assertLessEqual(len(text), SCRIPT_OUTPUT_MAX)

    def test_a_verdict_line_after_other_output_survives_a_long_log_tail(self):
        text = self.run_stdout(f"a note\nVERDICT: BLOCKED\n{RED_CI}\n" + "| log line\n" * SCRIPT_OUTPUT_MAX)
        self.assertEqual(verdicts.verdict(SCRIPT, text)[0], BLOCKED)
        self.assertIn(RED_CI, text)
        self.assertLessEqual(len(text), SCRIPT_OUTPUT_MAX)

    def test_short_output_is_kept_whole(self):
        r = self.run_blocked_step(2)
        self.assertEqual(r["result"], f"VERDICT: BLOCKED\n{REASON}\n" + _poll_lines(2))


if __name__ == "__main__":
    unittest.main()
