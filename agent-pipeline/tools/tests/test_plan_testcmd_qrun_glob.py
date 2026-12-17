"""Qrun-glob rule of the plan check: a Test: line that passes a glob or a bare test path to cs-qrun is an error; a shell program, the dev script and explicit paths pass."""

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
    "Test: cs-qrun -- python3 -m pytest test_*",
)
GOOD_LINES = (
    "Test: cs-qrun -- bash -c 'python3 -m pytest tests/test_*.py'",
    "Test: cs-qrun -- scripts/dev.sh ptest 'test_*.py'",
    "Test: cs-qrun -- uv run scripts/dev.sh ptest 'x*.py'",
    "Test: cs-qrun -- scripts/dev.sh pytest tests/test_x.py",
    "Test: cs-qrun -- grep -q 'x[0-9]' f",
    "Test: cs-qrun -- jq '.a[]' f",
    "Test: cs-qrun -- grep -E 'a|b?' f",
)


class QrunGlob(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = td.name

    def task(self, *lines):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: a.py\n" + "\n".join(lines) + "\n")

    # A glob or a bare test path given to cs-qrun is one error naming the project runner.

    def test_glob_or_bare_path_line_is_an_error_naming_the_runner(self):
        for line in BAD_LINES:
            self.task(line)
            got = plan_testcmd.check_qrun_glob(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(plan_testcmd.QRUN_GLOB_PREFIX), got[0])
            self.assertIn(plan_testcmd.QRUN_GLOB_USE, got[0])

    # A line chaining parts reports one bad part; a line without cs-qrun is not checked.

    def test_multi_part_line_gives_one_error(self):
        self.task("Test: cs-qrun -- scripts/dev.sh pytest a.py && cs-qrun -- 'x*.py'")
        got = plan_testcmd.check_qrun_glob(self.d, TID)
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(plan_testcmd.QRUN_GLOB_PREFIX), got[0])

    def test_line_without_cs_qrun_passes(self):
        self.task("Test: scripts/dev.sh pytest 'test_*.py'")
        self.assertEqual(plan_testcmd.check_qrun_glob(self.d, TID), [])

    # A shell program, the dev script and explicit paths pass, including a glob inside bash -c.

    def test_good_lines_pass(self):
        for line in GOOD_LINES:
            self.task(line)
            self.assertEqual(plan_testcmd.check_qrun_glob(self.d, TID), [], line)


if __name__ == "__main__":
    unittest.main()
