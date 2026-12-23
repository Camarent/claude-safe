"""ptest runs a test file with the tools folder on sys.path, as pytest does: a test that imports a sibling module with no path insert passes."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest

PROBE = "ptest_path_probe_mod"  # a module only the tools folder holds: the test file imports it with no path insert
MODULE = "VALUE = 1\n"
PASSING = "import unittest\nimport ptest_path_probe_mod\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(ptest_path_probe_mod.VALUE, 1)\n"
FAILING = "import unittest\nimport ptest_path_probe_mod\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(ptest_path_probe_mod.VALUE, 2)\n"


class PtestPathTest(unittest.TestCase):
    def make_tree(self, test_body):
        """A temp tools folder with the probe module and a tests folder holding test_a.py. -> the tests folder path."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tools = os.path.join(tmp.name, "tools")
        tests = os.path.join(tools, "tests")
        os.makedirs(tests)
        with open(os.path.join(tools, PROBE + ".py"), "w", encoding="utf-8") as f:
            f.write(MODULE)
        with open(os.path.join(tests, "test_a.py"), "w", encoding="utf-8") as f:
            f.write(test_body)
        return tests

    def test_sibling_import_passes_under_run_file(self):
        tests = self.make_tree(PASSING)
        result = ptest.run_file(tests, "test_a.py")
        self.assertEqual(result[1], 0, result[5])

    def test_failing_test_still_returns_nonzero(self):
        tests = self.make_tree(FAILING)
        result = ptest.run_file(tests, "test_a.py")
        self.assertNotEqual(result[1], 0, result[5])

    def test_subprocess_env_home(self):
        """The child test run sees a temp HOME, never the real one; the run writes nothing under it."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        tests = self.make_tree(PASSING)
        with mock.patch.dict(os.environ, {"HOME": home.name}):
            result = ptest.run_file(tests, "test_a.py")
        self.assertEqual(result[1], 0, result[5])
        self.assertEqual(os.listdir(home.name), [])


if __name__ == "__main__":
    unittest.main()
