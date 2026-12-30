"""The host-wide test worker cap: two ptest runs at once share it, a run waits while memory is low, and one worker may always run."""

import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import worker_slots
from pipeline.configuration import ENV_IN_PTEST, ENV_TEST_RESERVE_MB, ENV_TEST_WORKER_MB
from pipeline.worker_slots import Limits, may_start
from tests.support.tmpdirs import tracked_mkdtemp

LIMITS = Limits(workers=4, worker_mb=100, reserve_mb=1000, settle_s=60)
FILE = """import os, time, unittest


class T(unittest.TestCase):
    def test_a(self):
        start = time.monotonic()
        time.sleep(0.4)
        with open({log!r}, "a") as f:
            f.write(f"{{start}} {{time.monotonic()}}\\n")
"""


def most_at_once(spans):
    """-> the largest number of SPANS (start, end) that overlap."""
    return max(sum(s <= start < e for s, e in spans) for start, _ in spans)


class MayStart(unittest.TestCase):
    def test_the_free_memory_beside_the_reserve_decides(self):
        self.assertTrue(may_start(2, 0, 1100, LIMITS))
        self.assertFalse(may_start(2, 0, 1099, LIMITS))

    def test_a_worker_that_just_started_still_claims_its_memory(self):
        self.assertFalse(may_start(2, 1, 1100, LIMITS))
        self.assertTrue(may_start(2, 1, 1200, LIMITS))

    def test_the_cpu_count_is_the_most_and_one_may_always_run(self):
        self.assertFalse(may_start(4, 0, 10**6, LIMITS))
        self.assertFalse(may_start(4, 0, None, LIMITS))
        self.assertTrue(may_start(3, 0, None, LIMITS))
        self.assertTrue(may_start(0, 0, 0, LIMITS))


class Held(unittest.TestCase):
    def test_a_worker_waits_while_memory_is_low_and_starts_when_the_first_ends(self):
        folder = tracked_mkdtemp()
        said: list[str] = []
        order: list[str] = []
        waiting = threading.Event()

        def second():
            with worker_slots.held(folder, LIMITS, lambda: 10, lambda _s: waiting.set() or time.sleep(0.01), said.append):
                order.append("second")

        with worker_slots.held(folder, LIMITS, lambda: 10, time.sleep, said.append):
            other = threading.Thread(target=second)
            other.start()
            self.assertTrue(waiting.wait(10))
            order.append("first")
        other.join(10)
        self.assertEqual(order, ["first", "second"])
        self.assertEqual(len(said), 1)
        self.assertIn("memory is low", said[0])


class Release(unittest.TestCase):
    def test_a_slot_is_free_at_once_while_a_forked_process_still_holds_a_copy_of_its_file(self):
        folder = tracked_mkdtemp()
        dup: list[int] = []
        with worker_slots.held(folder, LIMITS._replace(workers=1), lambda: None, time.sleep, print):
            root = os.path.realpath(folder) + os.sep
            links = [p for p in Path("/proc/self/fd").iterdir() if p.is_symlink() and os.readlink(p).startswith(root)]
            dup += [os.dup(int(p.name)) for p in links]
        for fd in dup:
            self.addCleanup(os.close, fd)
        self.assertEqual(len(dup), 1)

        def no_wait(_seconds):
            raise AssertionError("the slot is still taken")

        with worker_slots.held(folder, LIMITS._replace(workers=1), lambda: None, no_wait, print):
            pass


class TwoRuns(unittest.TestCase):
    def runs(self, worker_mb):
        """Two real ptest runs at once, three files and three jobs each, that share one slot folder. -> (the spans of their tests, their output)."""
        d = Path(tracked_mkdtemp())
        log = d / "spans"
        env = {k: v for k, v in os.environ.items() if k != ENV_IN_PTEST}
        env.update({"QRUN_TMP_BASE": str(d), "HOME": str(d / "home"), ENV_TEST_WORKER_MB: str(worker_mb), ENV_TEST_RESERVE_MB: "1"})
        (d / "home").mkdir()
        procs = []
        for run in ("a", "b"):
            tests = d / run / "tests"
            tests.mkdir(parents=True)
            for n in range(3):
                (tests / f"test_{run}{n}.py").write_text(FILE.format(log=str(log)), encoding="utf-8")
            cmd = [sys.executable, "-I", os.path.join(TOOLS, "ptest.py"), "--dir", str(tests), "--jobs", "3"]
            procs.append(subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
        out = [p.communicate(timeout=120)[0] for p in procs]
        self.assertEqual([p.returncode for p in procs], [0, 0], out)
        return [tuple(map(float, line.split())) for line in log.read_text(encoding="utf-8").splitlines()], "".join(out)

    def test_two_runs_share_the_cap_when_memory_is_low(self):
        spans, out = self.runs(worker_mb=10**9)  # no host has that much: one worker at a time, over both runs
        self.assertEqual((len(spans), most_at_once(spans)), (6, 1))
        self.assertIn("a test worker waits", out)

    def test_a_run_that_a_test_starts_with_its_own_environment_does_not_wait_for_its_parent(self):
        d = Path(tracked_mkdtemp())
        inner, outer = d / "inner", d / "outer"
        inner.mkdir()
        outer.mkdir()
        (inner / "test_in.py").write_text(FILE.format(log=str(d / "spans")), encoding="utf-8")
        env = {"PATH": os.environ["PATH"], "HOME": str(d), "QRUN_TMP_BASE": str(d), ENV_TEST_WORKER_MB: str(10**9)}
        cmd = [sys.executable, "-I", os.path.join(TOOLS, "ptest.py"), "--dir"]
        call = f"subprocess.run({[*cmd, str(inner)]!r}, env={env!r}, check=True, timeout=30)"
        text = f"import subprocess, unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        {call}\n"
        (outer / "test_out.py").write_text(text, encoding="utf-8")
        p = subprocess.run([*cmd, str(outer)], env=env, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((d / "spans").exists())

    def test_two_runs_go_at_once_when_there_is_room(self):
        self.assertGreaterEqual(most_at_once(self.runs(worker_mb=1)[0]), min(2, os.cpu_count() or 1))


if __name__ == "__main__":
    unittest.main()
