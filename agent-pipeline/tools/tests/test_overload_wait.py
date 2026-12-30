"""A gate timeout of an overloaded host is waited out (30 min, then 1 hour) with no fixer run and no retry session; any other red is unchanged.
Fake host: no real sleep, clock or load read."""

import argparse
import contextlib
import functools
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from audit import final_check
from pipeline import branches, claude_proc, cli_feature, driver, gate_slots, overload_wait, slow_suite
from pipeline.configuration import ACCEPTANCE_STEP, BLOCKED, DONE, FAIL, OVERLOAD_WAITS_S, RETRO_DIR, SLOW_SUITE_FILE, TEST_TIMEOUT_EXIT
from pipeline.run import Run
from tests.support.tmpdirs import tracked_mkdtemp

CPUS = 8
NOON = 1_800_000_000.0  # the fake wall clock at the start
BUSY, IDLE = 20.0, 3.0  # 5-minute load averages above and below the threshold of CPUS
FIRST_WAIT, SECOND_WAIT = OVERLOAD_WAITS_S
QRUN_LINE = f"FAIL exit {TEST_TIMEOUT_EXIT} (log: /x.log)"


def report(*results):
    """-> the step output of a gate run whose RESULTS are (rc, output) pairs, built by the real report."""
    rows = [(f"cmd{n}", rc, 1800, text) for n, (rc, text) in enumerate(results)]
    return final_check.report(rows, {"cmd0": "t"})


TIMED_OUT_REPORT = report((TEST_TIMEOUT_EXIT, QRUN_LINE), (0, ""), (TEST_TIMEOUT_EXIT, "timed out after 1800s (ORCH_SCRIPT_TIMEOUT)"))
# the outputs the script steps print for runs stopped at their limit
TIMED_OUT = (
    f"VERDICT: {FAIL}\n`cs-qrun -- pytest` exited {TEST_TIMEOUT_EXIT}:\n{QRUN_LINE}",
    f"VERDICT: {BLOCKED}\n`pytest` could not run: Command '['pytest']' timed out after 540 seconds",
    f"VERDICT: {FAIL}\ntests are red after the merge\ntask-1: removed\n`pytest` exited {TEST_TIMEOUT_EXIT}:\nx",
    TIMED_OUT_REPORT,
    f"VERDICT: {FAIL}\nwave: script timed out after 1800s: x",
    f"VERDICT: {BLOCKED}\nwave: timed out, not verified: 900s limit: x",
    f"VERDICT: {BLOCKED}\n1 timed out\n- timed out, not verified exit {TEST_TIMEOUT_EXIT}: `pytest` -> x",
    f"VERDICT: {FAIL}\nrelated tests t.py did not finish in `w`: `pytest t.py` ran past 540 s and was stopped",
)
RED = f"VERDICT: {FAIL}\n`pytest` exited 1:\nassert 1 == 2"
# real reds, several of them quoting a timeout line in their output
NOT_ONLY_TIMEOUTS = (
    RED,
    f"{RED}\nwave: script timed out after 5s: x\n{QRUN_LINE}\n`y` exited {TEST_TIMEOUT_EXIT}:",
    f"VERDICT: {FAIL}\n`pytest` exited 1:\nE   'qrun: timeout after 540 s' != 'Command x timed out after 5 seconds'",
    report((TEST_TIMEOUT_EXIT, QRUN_LINE), (1, "FAIL exit 1 (log: /x.log)")),
    report((1, f"FAIL exit 1 (log: /x.log)\n{QRUN_LINE}")),
    f"VERDICT: {FAIL}\n1 of 3 commands passed\nFAIL (1800s) x\n  {QRUN_LINE}",  # a cut report: one red command is missing
)
GREEN = f"VERDICT: {DONE}\n1 Test line(s) green"


class FakeHost:
    def __init__(self, load=BUSY, stop_on_sleep=False):
        self.t = 0.0
        self.stopped = False
        self.load = lambda: (load, load, load)
        self.host = overload_wait.Host(self.read_load, lambda: CPUS, self.sleep, lambda: self.t, lambda: self.stopped, lambda: NOON + self.t, lambda: None)
        self.stop_on_sleep = stop_on_sleep

    def read_load(self):
        return self.load()

    def sleep(self, seconds):
        self.t += seconds
        self.stopped = self.stop_on_sleep


class ScriptStepTest(unittest.TestCase):
    def step(self, texts, host):
        """-> (result of the script step, its run count) when run k of the script prints TEXTS[k]."""
        c = SimpleNamespace(dir=tracked_mkdtemp(), w=tracked_mkdtemp(), host=host.host)
        runs = [{"result": t, "error": not t.startswith(f"VERDICT: {DONE}")} for t in texts]
        with mock.patch.object(driver, "run_script", autospec=True, side_effect=runs) as run:
            u = driver._script_step(c, {"id": "s1", "task": "task-1", "prompt": "p"}, {})
        return u, run.call_count

    def test_every_timeout_line_of_the_gate_tools_is_waited_out_once(self):
        for text in TIMED_OUT:
            with self.subTest(text=text):
                fake = FakeHost()
                u, runs = self.step([text, GREEN], fake)
                self.assertEqual((u["result"], runs, fake.t), (GREEN, 2, FIRST_WAIT))

    def test_second_timeout_waits_an_hour_more(self):
        fake = FakeHost()
        u, runs = self.step([TIMED_OUT[0], TIMED_OUT[0], GREEN], fake)
        self.assertEqual((u["result"], runs, fake.t), (GREEN, 3, FIRST_WAIT + SECOND_WAIT))

    def test_timeout_after_both_waits_stops_the_run_blocked(self):
        fake = FakeHost()
        u, runs = self.step([TIMED_OUT[0]] * 3, fake)
        self.assertEqual((runs, fake.t), (3, FIRST_WAIT + SECOND_WAIT))
        self.assertTrue(u["result"].startswith(f"VERDICT: {BLOCKED}\nwave: host overloaded"), u["result"])
        self.assertIn("FAIL exit 124", u["result"])

    def test_timeout_on_an_idle_host_is_unchanged(self):
        fake = FakeHost(load=IDLE)
        u, runs = self.step([TIMED_OUT[0]], fake)
        self.assertEqual((u["result"], runs, fake.t), (TIMED_OUT[0], 1, 0.0))

    def test_real_red_and_green_run_on_a_busy_host_are_unchanged(self):
        for text in (*NOT_ONLY_TIMEOUTS, f"{GREEN}\nFAIL lead-verified `x` exited {TEST_TIMEOUT_EXIT}:"):
            with self.subTest(text=text):
                fake = FakeHost()
                u, runs = self.step([text], fake)
                self.assertEqual((u["result"], runs, fake.t), (text, 1, 0.0))

    def test_driver_stop_ends_the_wait_with_no_rerun(self):
        fake = FakeHost(stop_on_sleep=True)
        u, runs = self.step([TIMED_OUT[0]], fake)
        self.assertEqual((u["stopped"], runs), (True, 1))
        self.assertLess(fake.t, FIRST_WAIT)

    def test_the_wait_ends_when_the_load_is_low_again_and_the_log_says_so(self):
        fake, err = FakeHost(), io.StringIO()
        fake.load = lambda: (BUSY, BUSY, BUSY) if fake.t < 300 else (IDLE, IDLE, BUSY)
        with contextlib.redirect_stderr(err):
            u, runs = self.step([TIMED_OUT[0], GREEN], fake)
        self.assertEqual((u["result"], runs, fake.t), (GREEN, 2, 300))
        start, end = err.getvalue().splitlines()
        self.assertIn(f"5-minute load {BUSY}, limit 12.0", start)
        self.assertIn(f"at {time.strftime('%H:%M', time.localtime(NOON + FIRST_WAIT))} at the latest (30 min)", start)
        self.assertIn(f"load is low again ({IDLE}) after 5 min", end)

    def test_one_low_average_does_not_end_the_wait(self):
        for dip in ((IDLE, BUSY, BUSY), (BUSY, IDLE, IDLE)):
            with self.subTest(dip=dip):
                fake = FakeHost()
                fake.load = functools.partial(lambda f, low: low if f.t else (BUSY, BUSY, BUSY), fake, dip)
                _, runs = self.step([TIMED_OUT[0], GREEN], fake)
                self.assertEqual((runs, fake.t), (2, FIRST_WAIT))


class NoHostTest(unittest.TestCase):
    def test_a_run_with_no_injected_host_waits_out_nothing(self):
        runs = []
        result = overload_wait.with_waits(lambda: runs.append(1), lambda _r: True, overload_wait.host_of(SimpleNamespace()))
        self.assertEqual((result, len(runs)), ((None, False), 1))

    def test_the_waits_are_read_from_the_project_named_by_dir(self):
        project_dir = tracked_mkdtemp()
        Path(project_dir, "pipeline.json").write_text(json.dumps({"tool_settings": {"overload_waits_s": [60]}}), encoding="utf-8")
        fake, runs = FakeHost(), []
        fake.load = lambda: (BUSY, BUSY, BUSY)
        overload_wait.with_waits(lambda: runs.append(1), lambda _r: True, fake.host, project_dir)
        self.assertEqual((len(runs), fake.t), (2, 60))

    def test_the_injected_host_reaches_the_stage_run_of_a_feature(self):
        host = FakeHost().host
        self.assertIs(overload_wait.host_of(Run.of(argparse.Namespace(dir=".", stage="s", host=host)).at(stage="t")), host)


class RealOutputTest(unittest.TestCase):
    def test_testrun_note_of_a_timed_out_line_is_a_timeout(self):
        def runner(argv, **_kw):
            raise subprocess.TimeoutExpired(argv, testrun.TIMEOUT_S)

        verdict, note = testrun._run_line(".", "pytest", runner, gate_slots.Slots(0))
        self.assertTrue(overload_wait.only_timeouts(f"VERDICT: {verdict}\n{note}"), note)


class SlowSuiteTest(unittest.TestCase):
    def rows_after(self, *outcomes):
        """-> the slow-suite rows left after an acceptance step whose run k times out (True) or passes (False) on a busy host."""
        c = SimpleNamespace(dir=tracked_mkdtemp(), w=tracked_mkdtemp(), host=FakeHost().host)
        slow_suite.record(c.w, "p", "older", 1, 1)
        left = iter(outcomes)

        def run_script(*_args, **_kw):
            if not next(left):
                return {"result": GREEN}
            slow_suite.record(c.w, "p", ACCEPTANCE_STEP, 900, 900)
            return {"result": TIMED_OUT[5]}

        with mock.patch.object(driver, "run_script", side_effect=run_script):
            driver._script_step(c, {"id": "s1", "task": ACCEPTANCE_STEP, "prompt": "p"}, {})
        return [r["step"] for r in slow_suite.slow_rows(os.path.join(c.w, RETRO_DIR, SLOW_SUITE_FILE))]

    def test_passing_rerun_drops_the_rows_of_the_overload_attempts(self):
        self.assertEqual(self.rows_after(True, True, False), ["older"])

    def test_giving_up_keeps_the_row_of_the_last_attempt(self):
        self.assertEqual(self.rows_after(True, True, True), ["older", ACCEPTANCE_STEP])


class StopLatchTest(unittest.TestCase):
    def test_stop_is_still_seen_after_the_signal_guard_exits(self):
        with mock.patch.object(claude_proc, "STOP_LATCHED", False), mock.patch.object(claude_proc, "kill_all"):
            with self.assertRaises(SystemExit), claude_proc.kill_on_signal():
                os.kill(os.getpid(), signal.SIGTERM)
            self.assertFalse(claude_proc.STOPPING)
            self.assertTrue(overload_wait.Host().stopping())
            with claude_proc.kill_on_signal():
                self.assertFalse(overload_wait.Host().stopping())


class BaseAndDoneWhenTest(unittest.TestCase):
    def test_preflight_gate_timeout_is_waited_out(self):
        fake, d = FakeHost(), tracked_mkdtemp()
        runs = [[("g", TEST_TIMEOUT_EXIT, 540, "")], [("g", 0, 300, "")]]
        with (
            mock.patch.object(final_check, "commands", return_value=["g"]),
            mock.patch.object(final_check, "run_all", side_effect=runs),
        ):
            msg = branches._run_preflight(argparse.Namespace(dir=d, stage="s", host=fake.host), {}, d, d, "")
        self.assertEqual((msg, fake.t), ("", FIRST_WAIT))

    def test_preflight_with_a_real_red_next_to_a_timeout_is_reported_at_once(self):
        fake, d = FakeHost(), tracked_mkdtemp()
        results = [("g", TEST_TIMEOUT_EXIT, 540, ""), ("h", 1, 3, "boom")]
        with (
            mock.patch.object(final_check, "commands", return_value=["g", "h"]),
            mock.patch.object(final_check, "run_all", side_effect=[results]),
        ):
            msg = branches._run_preflight(argparse.Namespace(dir=d, stage="s", host=fake.host), {}, d, d, "")
        self.assertIn("gate h: FAILED", msg)
        self.assertEqual(fake.t, 0.0)

    def test_done_when_timeout_is_waited_out(self):
        fake, d = FakeHost(), tracked_mkdtemp()
        with open(os.path.join(d, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({}, f)
        once = f"test -f ran && exit 0; touch ran; exit {TEST_TIMEOUT_EXIT}"  # red the first run only
        ok, _ = cli_feature.run_done_when(SimpleNamespace(dir=d, feature="f", host=fake.host), {"dir": "01", "done_when": once})
        self.assertEqual((ok, fake.t), (True, FIRST_WAIT))


if __name__ == "__main__":
    unittest.main()
