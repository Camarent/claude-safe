"""Qrun-glob rule of the plan check: a Test: line that passes a glob or a bare test path to cs-qrun is an error (C1); a shell program, the dev script and explicit paths pass (C2)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_testcmd

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
BAD_LINES = (
    "Test: cs-qrun -- 'test_x*.py'",
    "Test: cs-qrun -- pytest tests/test_[ab].py",
    "Test: cs-qrun -- pytest tests/test_x?.py",
    "Test: cs-qrun -- tests/test_x.py",
    "Test: cs-qrun -- 'tests/test_x.py'",
)
GOOD_LINES = (
    "Test: cs-qrun -- bash -c 'python3 -m pytest tests/test_*.py'",
    "Test: cs-qrun -- scripts/dev.sh ptest 'test_*.py'",
    "Test: cs-qrun -- scripts/dev.sh pytest tests/test_x.py",
)


class QrunGlob(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = td.name

    def task(self, *lines):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: a.py\n" + "\n".join(lines) + "\n")

    # C1: a glob or a bare test path given to cs-qrun is one error naming the project runner.

    def test_glob_or_bare_path_line_is_an_error_naming_the_runner(self):
        for line in BAD_LINES:
            self.task(line)
            got = plan_testcmd.check_qrun_glob(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(plan_testcmd.QRUN_GLOB_PREFIX), got[0])
            self.assertIn(plan_testcmd.QRUN_GLOB_USE, got[0])

    # C2: a shell program, the dev script and explicit paths pass, including a glob inside bash -c.

    def test_good_lines_pass(self):
        for line in GOOD_LINES:
            self.task(line)
            self.assertEqual(plan_testcmd.check_qrun_glob(self.d, TID), [], line)


if __name__ == "__main__":
    unittest.main()
