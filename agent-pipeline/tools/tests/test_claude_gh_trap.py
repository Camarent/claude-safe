"""The claude and gh trap: a real call is logged and fails the file; a test's own fake on PATH wins."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest
from pipeline.cmd_trap import logged_calls, trapped_path, write_trap

CALLS_GH = """import subprocess
import unittest


class CallsGh(unittest.TestCase):
    def test_calls_gh(self):
        subprocess.run(["gh", "auth", "status"], check=False)
"""

OWN_FAKE_GH = """import os
import subprocess
import unittest


class OwnFakeGh(unittest.TestCase):
    def test_own_fake_wins(self):
        own = os.path.join(os.environ["OWN_FAKE_DIR"], "gh")
        with open(own, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\\necho mine\\n")
        os.chmod(own, 0o755)
        env = {**os.environ, "PATH": os.environ["OWN_FAKE_DIR"] + os.pathsep + os.environ["PATH"]}
        out = subprocess.run(["gh"], env=env, capture_output=True, text=True, check=True).stdout
        self.assertEqual(out, "mine\\n")
"""


NESTED_CALLS_GH = """import subprocess
import unittest


class NestedCallsGh(unittest.TestCase):
    def test_calls_gh(self):
        subprocess.run(["gh", "auth", "status"], check=False)
"""


class ClaudeGhTrapTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="trap-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_trap_logs_the_call_and_fails_it(self):
        trap_dir = self.root / "trap"
        trap_dir.mkdir()
        log = write_trap(trap_dir)
        done = subprocess.run(
            ["gh", "pr", "list"], env={"PATH": str(trap_dir), "HOME": os.environ.get("HOME", "")}, capture_output=True, text=True, check=False
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual([c.split(" [")[0] for c in logged_calls(log)], ["gh pr list"])

    def test_run_file_fails_and_names_the_file_that_calls_gh(self):
        tests_dir = self.root / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_calls_gh.py").write_text(CALLS_GH, encoding="utf-8")
        result = ptest.run_file(str(tests_dir), "test_calls_gh.py")
        self.assertNotEqual(result[1], 0)
        self.assertIn("test_calls_gh.py: claude or gh was called for real", result[5])

    def test_own_fake_on_path_wins_over_the_trap(self):
        tests_dir = self.root / "tests"
        tests_dir.mkdir()
        own_dir = self.root / "own"
        own_dir.mkdir()
        (tests_dir / "test_own_fake_gh.py").write_text(OWN_FAKE_GH, encoding="utf-8")
        with mock.patch.dict(os.environ, {"OWN_FAKE_DIR": str(own_dir)}):
            result = ptest.run_file(str(tests_dir), "test_own_fake_gh.py")
        self.assertEqual(result[1], 0, result[5])

    def test_pytest_run_fails_the_worker_test_that_calls_gh(self):
        # nested pytest under xdist: the worker must fail its own test, the controller's exit follows the test reports
        tests_dir = Path(__file__).resolve().parent
        nested = tests_dir / "test_nested_trap_tmp.py"
        nested.write_text(NESTED_CALLS_GH, encoding="utf-8")
        self.addCleanup(nested.unlink, True)
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-n", "2", "-p", "no:cacheprovider", nested.name],
            cwd=tests_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("called for real", done.stdout + done.stderr)

    def test_trapped_path_puts_the_trap_first(self):
        self.assertEqual(trapped_path(Path("/trap"), "/usr/bin:/bin"), os.pathsep.join(["/trap", "/usr/bin:/bin"]))


if __name__ == "__main__":
    unittest.main()
