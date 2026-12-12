import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from tests.support.tmpdirs import tracked_mkdtemp

BODY = "def test_x():\n    assert True\n"
GIT_USER = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
BASE = ["tests/test_base.py"]
PY_LINE = "Test: pytest tests/test_listed.py\n"
TS_LINE = "Test: npx vitest run tests/test_listed.ts\n"


def repo(test_line, changed):
    """A git repo: a base commit holding BASE and the brief, then a commit adding CHANGED. Removed when the test ends."""
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    with open(f"{d}/.work/s/t1.md", "w") as f:
        f.write("# t\n" + test_line)
    subprocess.run(["git", "init", "-q"], cwd=d, check=True, capture_output=True)
    _write(d, BASE)
    _commit(d, "base")
    _write(d, changed)
    _commit(d, "task")
    return d


def _write(d, paths):
    for path in paths:
        full = os.path.join(d, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(BODY)


def _commit(d, message):
    subprocess.run(["git", "add", "-A"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", *GIT_USER, "commit", "-q", "-m", message], cwd=d, check=True, capture_output=True)


class TestMixedChangedTestRunners(unittest.TestCase):
    PY_A = "tests/test_a.py"
    PY_C = "tests/test_c.py"
    TS_B = "tests/test_b.ts"

    def run_case(self, test_line, changed):
        d = repo(test_line, changed)
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [], diff_fn=lambda *_a: "")
        return verdict, note, calls

    def test_vitest_line_runs_only_the_ts_file_and_notes_the_py_file(self):
        verdict, note, calls = self.run_case(TS_LINE, [self.PY_A, self.TS_B])
        self.assertEqual(verdict, "DONE")
        self.assertIn(["npx", "vitest", "run", self.TS_B], calls)
        self.assertFalse(any(self.PY_A in argv for argv in calls))
        self.assertIn(self.PY_A, note)
        self.assertIn("left to the phase gate", note)

    def test_pytest_line_runs_only_the_py_file_and_notes_the_ts_file(self):
        verdict, note, calls = self.run_case(PY_LINE, [self.PY_A, self.TS_B])
        self.assertEqual(verdict, "DONE")
        self.assertIn(["pytest", self.PY_A], calls)
        self.assertFalse(any(self.TS_B in argv for argv in calls))
        self.assertIn(self.TS_B, note)
        self.assertIn("left to the phase gate", note)

    def test_two_py_files_under_a_pytest_line_both_run_in_one_call(self):
        verdict, _note, calls = self.run_case(PY_LINE, [self.PY_A, self.PY_C])
        self.assertEqual(verdict, "DONE")
        self.assertIn(["pytest", self.PY_A, self.PY_C], calls)
