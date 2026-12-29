"""A gate timeout of an overloaded host is waited out (30 min, then 1 hour) with no fixer run and no retry session; any other red is unchanged.
Fake host: no real sleep, clock or load read."""

import argparse
import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_wave
import testrun
from audit import final_check
from pipeline import branches, cli_feature, driver, overload_wait
from pipeline.configuration import BLOCKED, DONE, FAIL, OVERLOAD_WAITS_S, TEST_TIMEOUT_EXIT
from tests import test_merge_wave
from tests.support.tmpdirs import tracked_mkdtemp

CPUS = 8
BUSY, IDLE = 20.0, 3.0  # 5-minute load averages above and below the threshold of CPUS
FIRST_WAIT, SECOND_WAIT = OVERLOAD_WAITS_S
# the report lines the gate tools print for a run stopped at its limit
TIMED_OUT = (
    f"VERDICT: {FAIL}\n`cs-qrun -- pytest` exited {TEST_TIMEOUT_EXIT}:\nFAIL exit {TEST_TIMEOUT_EXIT} (log: /x.log)",
    f"VERDICT: {BLOCKED}\n`pytest` could not run: Command '['pytest']' timed out after 540 seconds",
    f"VERDICT: {FAIL}\ngate t: FAILED (1800s) x\n  FAIL exit {TEST_TIMEOUT_EXIT} (log: /x.log)",
    f"VERDICT: {FAIL}\nwave: script timed out after 1800s: x",
    f"VERDICT: {BLOCKED}\nwave: timed out, not verified: 900s limit: x",
    f"VERDICT: {FAIL}\nrelated tests t.py did not finish in `w`: `pytest t.py` ran past 540 s and was stopped",
)
RED = f"VERDICT: {FAIL}\n`pytest` exited 1:\nassert 1 == 2"
GREEN = f"VERDICT: {DONE}\n1 Test line(s) green"


class FakeHost:
    def __init__(self, load=BUSY, stop_on_sleep=False):
        self.t = 0.0
        self.stopped = False
        self.host = overload_wait.Host(lambda: (load, load, load), lambda: CPUS, self.sleep, lambda: self.t, lambda: self.stopped)
        self.stop_on_sleep = stop_on_sleep

    def sleep(self, seconds):
        self.t += seconds
        self.stopped = self.stop_on_sleep


class ScriptStepTest(unittest.TestCase):
    def step(self, texts, host):
        """-> (result of the script step, its run count) when run k of the script prints TEXTS[k]."""
        c = SimpleNamespace(dir=tracked_mkdtemp(), w=tracked_mkdtemp())
        runs = [{"result": t, "error": not t.startswith(f"VERDICT: {DONE}")} for t in texts]
        with mock.patch.object(driver, "run_script", autospec=True, side_effect=runs) as run:
            u = driver._script_step(c, {"id": "s1", "task": "task-1", "prompt": "p"}, {}, host.host)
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

    def test_red_test_and_green_run_on_a_busy_host_are_unchanged(self):
        for text in (RED, f"{GREEN}\nFAIL lead-verified `x` exited 124:"):
            with self.subTest(text=text):
                fake = FakeHost()
                u, runs = self.step([text], fake)
                self.assertEqual((u["result"], runs, fake.t), (text, 1, 0.0))

    def test_driver_stop_ends_the_wait_with_no_rerun(self):
        fake = FakeHost(stop_on_sleep=True)
        u, runs = self.step([TIMED_OUT[0]], fake)
        self.assertEqual((u["stopped"], runs), (True, 1))
        self.assertLess(fake.t, FIRST_WAIT)


class RealOutputTest(unittest.TestCase):
    def test_testrun_note_of_a_timed_out_line_is_a_timeout(self):
        def runner(argv, **_kw):
            raise subprocess.TimeoutExpired(argv, testrun.TIMEOUT_S)

        _verdict, note = testrun._run_line(".", "pytest", runner, (0, None))
        self.assertTrue(overload_wait.timed_out(note), note)

    def test_gate_report_of_a_timed_out_command_is_a_timeout(self):
        report = final_check.report([("x", TEST_TIMEOUT_EXIT, 1800, f"FAIL exit {TEST_TIMEOUT_EXIT} (log: /x.log)")], {"x": "t"})
        self.assertTrue(overload_wait.timed_out(report), report)


class BaseAndDoneWhenTest(unittest.TestCase):
    def test_preflight_gate_timeout_is_waited_out(self):
        fake, d = FakeHost(), tracked_mkdtemp()
        runs = [[("g", TEST_TIMEOUT_EXIT, 540, "")], [("g", 0, 300, "")]]
        with (
            mock.patch.object(final_check, "commands", return_value=["g"]),
            mock.patch.object(final_check, "run_all", side_effect=runs),
        ):
            msg = branches._run_preflight(argparse.Namespace(dir=d, stage="s"), {}, d, d, "", fake.host)
        self.assertEqual((msg, fake.t), ("", FIRST_WAIT))

    def test_done_when_timeout_is_waited_out(self):
        fake, d = FakeHost(), tracked_mkdtemp()
        with open(os.path.join(d, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({}, f)
        once = "test -f ran && exit 0; touch ran; echo 'qrun: timeout after 540 s'; exit 124"  # red the first run only
        ok, _ = cli_feature.run_done_when(SimpleNamespace(dir=d, feature="f"), {"dir": "01", "done_when": once}, fake.host)
        self.assertEqual((ok, fake.t), (True, FIRST_WAIT))


class MergeRerunTest(unittest.TestCase):
    """The merge step is the one script step that changes the repo before its gate: the rerun after a red gate must land."""

    def test_rerun_after_a_timed_out_merge_gate_is_done(self):
        repo = test_merge_wave.MergeWaveTest()  # its setUp builds the stage repo; never run as a test here
        repo.setUp()
        self.addCleanup(repo.doCleanups)
        repo._job("task-1", "a")
        repo._job("task-2", "b")
        repo.cfg["gates"] = [{"name": "t", "cmd": f"sh -c 'exit {TEST_TIMEOUT_EXIT}'"}]
        repo._cfg()
        v, text = merge_wave.run(repo.t, "s", ["task-1", "task-2"])
        self.assertTrue(v == FAIL and overload_wait.timed_out(text), text)
        repo.cfg["gates"] = [{"name": "t", "cmd": "true"}]
        repo._cfg()
        v, text = merge_wave.run(repo.t, "s", ["task-1", "task-2"])
        self.assertEqual(v, DONE, text)


if __name__ == "__main__":
    unittest.main()
