"""A test run leaves nothing behind in the temp dir: run tests as a child with its own TMPDIR and list what stays."""

import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from concurrent.futures import ThreadPoolExecutor

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_FILES = [
    "test_ledger.py",
    "test_cmd_guard.py",
    "test_commit.py",
    "test_util_jsonl.py",
]  # mkdtemp in setUp, in the test, TemporaryDirectory (test_wt.py alone takes 3 s: too slow for a sample)
DECOY = """
import tempfile
import unittest


class Decoy(unittest.TestCase):
    def test_leaks(self):
        tempfile.mkdtemp()
        tempfile.mkstemp()
"""
TRACKED = """
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.tmpdirs import tracked_mkdtemp, tracked_tmpdir


class Tracked(unittest.TestCase):
    def test_cleans(self):
        tracked_mkdtemp()
        tracked_tmpdir()
"""


FAILING = """
import shutil
import tempfile
import unittest


class Failing(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_fails(self):
        raise AssertionError("synthetic failure")
"""
FAILING_NAME = "test_failing_synthetic.py"
PTEST = os.path.join(TOOLS, "ptest.py")


def leftovers(pattern, cwd):
    """Run unittest discovery of files matching `pattern` under cwd (as ptest.py does) with a fresh TMPDIR; -> names left in that TMPDIR."""
    scratch = tempfile.mkdtemp()
    try:
        env = dict(os.environ, TMPDIR=scratch)
        cmd = [sys.executable, "-I", "-m", "unittest", "discover", "-s", ".", "-p", pattern]
        subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, check=False)
        return sorted(os.listdir(scratch))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


class TmpLeakTest(unittest.TestCase):
    def module_dir(self, name, code):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
        with open(os.path.join(d, name + ".py"), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(code))
        return d

    def test_decoy_leak_is_detected(self):
        d = self.module_dir("decoy_leak", DECOY)
        self.assertEqual(len(leftovers("decoy_leak.py", cwd=d)), 2)

    def test_tracked_helpers_leave_nothing(self):
        d = self.module_dir("tests/tracked_ok", TRACKED)
        shutil.copytree(os.path.join(TOOLS, "tests", "support"), os.path.join(d, "tests", "support"), ignore=shutil.ignore_patterns("__pycache__"))
        self.assertEqual(leftovers("tracked_ok.py", cwd=os.path.join(d, "tests")), [])

    def test_sample_of_suite_leaves_nothing(self):
        # the sample files are independent (own TMPDIR each): run their child processes side by side
        with ThreadPoolExecutor(len(SAMPLE_FILES)) as pool:
            found = dict(zip(SAMPLE_FILES, pool.map(lambda name: leftovers(name, cwd=os.path.join(TOOLS, "tests")), SAMPLE_FILES), strict=True))
        for name in SAMPLE_FILES:
            with self.subTest(name):
                self.assertEqual(found[name], [])

    def failing_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, FAILING_NAME), "w", encoding="utf-8") as f:
            f.write(FAILING)
        return d

    def run_ptest_on_failing(self, extra):
        """Run ptest on a failing file with its own TMPDIR (never the shared /tmp, other processes write there); -> (exit code, names left in that TMPDIR)."""
        d = self.failing_file()
        scratch = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        env = dict(os.environ, TMPDIR=scratch)
        proc = subprocess.run([sys.executable, "-I", PTEST, "--dir", d, *extra, FAILING_NAME], cwd=d, env=env, capture_output=True, text=True, check=False)
        return proc.returncode, sorted(os.listdir(scratch))

    def test_failing_file_leaves_tmp_unchanged(self):
        code, left = self.run_ptest_on_failing([])
        self.assertEqual(code, 1)
        self.assertEqual(left, [])

    def test_failing_file_shuffled_leaves_tmp_unchanged(self):
        code, left = self.run_ptest_on_failing(["--shuffle=1"])
        self.assertEqual(code, 1)
        self.assertEqual(left, [])

    def test_failing_file_leaves_no_scratch(self):
        # the failing test's setUp dir must be removed by its own cleanup: the child TMPDIR stays empty
        d = self.failing_file()
        scratch = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)
        env = dict(os.environ, TMPDIR=scratch)
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "unittest", "discover", "-s", ".", "-p", FAILING_NAME], cwd=d, env=env, capture_output=True, check=False
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(os.listdir(scratch), [])


if __name__ == "__main__":
    unittest.main()
