"""live_children finds a started child until it is stopped; the conftest guard fails a session that leaves one."""

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.support.child_leak import live_children

TESTS = Path(__file__).resolve().parent


def start_sleeper() -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # stopped by the caller


class LiveChildrenTest(unittest.TestCase):
    def test_lists_a_running_child_and_drops_it_once_stopped(self):
        child = start_sleeper()
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertIn(child.pid, [pid for pid, _ in live_children()])
        child.kill()
        child.wait()
        self.assertNotIn(child.pid, [pid for pid, _ in live_children()])

    def test_a_missing_proc_dir_lists_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(live_children(proc=Path(d, "absent")), [])

    def test_a_process_is_not_its_own_child(self):
        self.assertNotIn(os.getpid(), [pid for pid, _ in live_children()])


class SessionGuardTest(unittest.TestCase):
    @staticmethod
    def kill_recorded(pidfile: Path) -> None:
        if pidfile.exists():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pidfile.read_text(encoding="utf-8")), signal.SIGKILL)

    def run_inner(self, body: str) -> subprocess.CompletedProcess:
        inner = tempfile.TemporaryDirectory(prefix="leak-")
        self.addCleanup(inner.cleanup)
        Path(inner.name, "test_inner.py").write_text(textwrap.dedent(body), encoding="utf-8")
        Path(inner.name, "conftest.py").write_text(f"pytest_plugins = []\nexec(open({str(TESTS / 'conftest.py')!r}).read())\n", encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", inner.name],
            capture_output=True,
            text=True,
            cwd=str(TESTS.parent),
            env={**os.environ, "PYTHONPATH": str(TESTS.parent)},
            timeout=120,
            check=False,
        )

    def test_a_test_that_leaves_a_child_fails_the_session(self):
        pidfile = Path(tempfile.mkdtemp(prefix="leak-pid-"), "pid")
        self.addCleanup(shutil.rmtree, pidfile.parent, ignore_errors=True)
        self.addCleanup(self.kill_recorded, pidfile)
        r = self.run_inner(
            f"""
            import subprocess, sys
            def test_leaves_one():
                p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
                open({str(pidfile)!r}, "w").write(str(p.pid))
            """
        )
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("leaked child processes", r.stderr)

    def test_a_test_that_stops_its_child_passes(self):
        r = self.run_inner(
            """
            import subprocess, sys
            def test_stops_it():
                p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
                p.kill()
                p.wait()
            """
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
