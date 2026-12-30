"""The tests that run qrun write no gate-run record of the repo they are started in: the real log holds runs of real gates only."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.gate_record import RECORD_FILE
from tests.support.tmpdirs import tracked_mkdtemp

TESTS = Path(__file__).resolve().parent
QRUN_CALL = "qrun.main("  # an in-process run: it records in the repo of the test's own cwd


def files_running_qrun() -> list[Path]:
    """-> the test files that run qrun in-process, and every test_qrun*.py file."""
    found = {p for p in TESTS.glob("test_*.py") if QRUN_CALL in p.read_text(encoding="utf-8")} | set(TESTS.glob("test_qrun*.py"))
    return sorted(found - {Path(__file__).resolve()})


class RealLogUntouchedTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()  # stands for the checkout: a clean git repo, the cwd ptest gives every test file
        for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base"]):
            subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True)
        self.log = Path(self.repo, ".git", RECORD_FILE)

    def run_here(self, *cmd):
        return subprocess.run([sys.executable, "-I", *map(str, cmd)], cwd=self.repo, capture_output=True, text=True, check=False, timeout=300)

    def test_a_qrun_run_in_the_repo_is_recorded(self):
        """Control: the record of this scratch repo works, so its absence below means that no test wrote one."""
        self.run_here(TESTS.parent / "qrun.py", "--log", self.log.with_name("q.log"), "--", "true")
        self.assertTrue(self.log.exists())

    def test_the_qrun_tests_leave_the_log_of_their_start_repo_alone(self):
        files = files_running_qrun()
        self.assertIn(TESTS / "test_qrun_fakes.py", files)
        for f in files:
            self.log.unlink(missing_ok=True)
            with self.subTest(file=f.name):
                r = self.run_here(f)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])
                self.assertFalse(self.log.exists(), self.log.read_text(encoding="utf-8")[:500] if self.log.exists() else "")


if __name__ == "__main__":
    unittest.main()
