"""session_members finds processes left alive in a session; ptest.run_file fails a test file that leaves one and kills it."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest
from pipeline.session_procs import kill_members, session_members

SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]  # stopped by the test that starts it
LEAKING_TEST = (
    "import subprocess, sys, unittest\n"
    "class T(unittest.TestCase):\n"
    "    def test_leaves_a_child(self):\n"
    f"        p = subprocess.Popen({SLEEPER!r})\n"
    "        open(sys.argv[0] + '.pid', 'w').write(str(p.pid))\n"
)
CLEAN_TEST = "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n"


def alive(pid):
    """True while PID runs; a killed process nobody has reaped yet (zombie) counts as gone."""
    try:
        state = Path("/proc", str(pid), "stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):  # the entry can vanish between listing and reading (ESRCH)
        return False
    return state != "Z"


class SessionMembersTest(unittest.TestCase):
    def test_lists_a_member_until_it_is_stopped(self):
        child = subprocess.Popen(SLEEPER, start_new_session=True)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertIn(child.pid, [pid for pid, _ in session_members(child.pid)])
        child.kill()
        child.wait()
        self.assertEqual(session_members(child.pid), [])

    def test_a_missing_proc_dir_lists_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(session_members(1, proc=Path(d, "absent")), [])

    def test_kill_members_stops_them_and_ignores_a_gone_pid(self):
        child = subprocess.Popen(SLEEPER, start_new_session=True)
        self.addCleanup(child.kill)
        kill_members([(child.pid, "x"), (2**22 + 12345, "gone")])
        self.assertEqual(child.wait(timeout=10), -signal.SIGKILL)


class RunFileLeakTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="leak-run-")
        self.addCleanup(__import__("shutil").rmtree, self.d, ignore_errors=True)

    def write(self, name, body):
        Path(self.d, name).write_text(body, encoding="utf-8")

    def test_a_file_that_leaves_a_child_fails_and_the_child_is_killed(self):
        self.write("test_leaks.py", LEAKING_TEST.replace("sys.argv[0]", repr(os.path.join(self.d, "test_leaks.py"))))
        pidfile = Path(self.d, "test_leaks.py.pid")
        self.addCleanup(lambda: pidfile.exists() and alive(int(pidfile.read_text())) and os.kill(int(pidfile.read_text()), signal.SIGKILL))
        _, rc, _, _, _, whole = ptest.run_file(self.d, "test_leaks.py")
        self.assertEqual(rc, 1, whole)
        self.assertIn("leaked child processes", whole)
        pid = int(pidfile.read_text())
        deadline = time.monotonic() + 10
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(pid), "the leaked child must be killed")

    def test_a_clean_file_passes(self):
        self.write("test_clean.py", CLEAN_TEST)
        _, rc, _, _, _, whole = ptest.run_file(self.d, "test_clean.py")
        self.assertEqual(rc, 0, whole)


if __name__ == "__main__":
    unittest.main()
