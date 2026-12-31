"""A script step waits out a hand merge in the checkout the tools run from, and a red run that such a merge overlapped runs once more.
Fake host: no real sleep, clock or git."""

import contextlib
import io
import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, driver, overload_wait
from pipeline.configuration import CONFLICT_MARKER, DONE, FAIL, MERGE_BATCH_STEP_PREFIX, MERGE_SETTLE_WAIT_S, TOOLS_DIR
from tests.support.gitrepo import fresh_repo, git
from tests.support.tmpdirs import tracked_mkdtemp

GREEN = f"VERDICT: {DONE}\nok"
RED = f"VERDICT: {FAIL}\nassert 1 == 2"
CRASH = f'  File "{TOOLS_DIR}/pipeline/configuration/tuning.py", line 3\n    {CONFLICT_MARKER}HEAD\nSyntaxError: invalid syntax'


class FakeHost:
    """The tools dir is unmerged while the clock is in one of MERGES, (start, end) pairs."""

    def __init__(self, *merges, stop_at=None):
        self.t, self.merges, self.stop_at = 0.0, merges, stop_at
        self.host = overload_wait.Host(
            load=lambda: (0.0, 0.0, 0.0),
            cpus=lambda: 8,
            sleep=self.sleep,
            now=lambda: self.t,
            wall=lambda: self.t,
            stopping=self.stopping,
            unmerged=self.unmerged,
        )

    def sleep(self, seconds):
        self.t += seconds

    def stopping(self):
        return self.stop_at is not None and self.t >= self.stop_at

    def unmerged(self):
        return next((start for start, end in self.merges if start <= self.t < end), None)


class ScriptStepTest(unittest.TestCase):
    def step(self, fake, runs, task="task-1"):
        """-> (the step's result text, the clock at each start) when run k of the script takes and prints RUNS[k]."""
        starts, left = [], list(runs)

        def script(*_a, **_k):
            seconds, text = left.pop(0)
            starts.append(fake.t)
            fake.t += seconds
            return {"result": text, "error": text != GREEN}

        c = SimpleNamespace(dir=tracked_mkdtemp(), w=tracked_mkdtemp(), host=fake.host)
        with mock.patch.object(driver, "run_script", side_effect=script), contextlib.redirect_stderr(io.StringIO()) as self.err:
            u = driver._script_step(c, {"id": "s1", "task": task, "prompt": "p"}, {})
        return u["result"], starts

    def test_a_step_dispatched_during_a_merge_starts_after_it(self):
        self.assertEqual(self.step(FakeHost((0, 60)), [(1, GREEN)]), (GREEN, [60]))
        self.assertIn("step task-1 waits for a hand merge", self.err.getvalue())

    def test_a_red_run_that_a_merge_overlapped_runs_again(self):
        self.assertEqual(self.step(FakeHost((5, 60)), [(10, CRASH), (1, GREEN)]), (GREEN, [0, 60]))

    def test_a_crash_on_a_conflict_marker_runs_again_when_the_merge_already_ended(self):
        self.assertEqual(self.step(FakeHost((5, 8)), [(10, CRASH), (1, GREEN)]), (GREEN, [0, 10]))

    def test_a_green_run_reports_after_the_merge_with_no_second_run(self):
        fake = FakeHost((5, 60))
        self.assertEqual(self.step(fake, [(10, GREEN)]), (GREEN, [0]))
        self.assertEqual(fake.t, 60)

    def test_a_real_red_stays_red(self):
        self.assertEqual(self.step(FakeHost(), [(10, RED)]), (RED, [0]))  # no merge: one run
        self.assertEqual(self.step(FakeHost((5, 60)), [(10, RED), (10, RED)]), (RED, [0, 60]))

    def test_the_wait_is_capped_and_a_stop_ends_it(self):
        self.assertEqual(self.step(FakeHost((0, 10 * MERGE_SETTLE_WAIT_S)), [(0, GREEN)]), (GREEN, [MERGE_SETTLE_WAIT_S]))
        self.assertEqual(self.step(FakeHost((0, 600), stop_at=30), [(0, GREEN)]), (GREEN, [30]))

    def test_all_steps_share_one_cap_per_merge_and_none_reruns_while_it_is_on(self):
        fake = FakeHost((0, 10 * MERGE_SETTLE_WAIT_S))
        self.assertEqual(self.step(fake, [(10, CRASH)]), (CRASH, [MERGE_SETTLE_WAIT_S]))
        self.assertEqual(self.step(fake, [(10, CRASH)]), (CRASH, [MERGE_SETTLE_WAIT_S + 10]))
        self.assertEqual(fake.t, MERGE_SETTLE_WAIT_S + 20)

    def test_a_merge_step_reports_its_own_conflict_at_once(self):
        fake = FakeHost((5, 600))
        self.assertEqual(self.step(fake, [(10, RED)], task=f"{MERGE_BATCH_STEP_PREFIX}1"), (RED, [0]))
        self.assertEqual(fake.t, 10)


class RestartTest(unittest.TestCase):
    def test_the_driver_restarts_after_the_merge(self):
        fake = FakeHost((0, 60))
        c = SimpleNamespace(log=os.path.join(tracked_mkdtemp(), "orch.jsonl"), metrics=os.path.join(tracked_mkdtemp(), "m.jsonl"), host=fake.host)
        seen = []
        with (
            mock.patch.object(cli_wave.driver, "run_slots", return_value={"action": "reexec"}),
            mock.patch.object(cli_wave.driver_reexec, "reexec_now", side_effect=lambda **_k: seen.append(fake.t)),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cli_wave.run_loop(SimpleNamespace(tools_baseline="x", reexec=mock.Mock()), c)
        self.assertEqual(seen, [60])


class RealConflictTest(unittest.TestCase):
    def test_the_host_reads_a_conflict_under_the_tools_dir(self):
        repo = fresh_repo(os.path.join(tracked_mkdtemp(), "r"), "main")
        tools = os.path.join(repo, "tools")
        os.makedirs(tools)

        def commit(text):
            with open(os.path.join(tools, "a.py"), "w", encoding="utf-8") as fh:
                fh.write(text)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", text)

        commit("base")
        git(repo, "checkout", "-qb", "job")
        commit("job")
        git(repo, "checkout", "-q", "main")
        commit("main")
        with mock.patch.object(overload_wait, "TOOLS_DIR", tools):
            self.assertIsNone(overload_wait.Host().unmerged())
            git(repo, "merge", "--squash", "job", check=False)
            self.assertAlmostEqual(overload_wait.Host().unmerged() or 0.0, time.time(), delta=60)
            os.remove(os.path.join(repo, ".git", "AUTO_MERGE"))  # an unknown start: still unmerged, with the cap over
            self.assertEqual(overload_wait.Host().unmerged(), 0.0)
            git(repo, "checkout", "--ours", "tools/a.py")
            git(repo, "add", "tools/a.py")
            self.assertIsNone(overload_wait.Host().unmerged())
        with mock.patch.object(overload_wait, "TOOLS_DIR", tracked_mkdtemp()):  # installed tools: no git checkout
            self.assertIsNone(overload_wait.Host().unmerged())


if __name__ == "__main__":
    unittest.main()
