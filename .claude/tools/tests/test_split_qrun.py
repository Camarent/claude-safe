"""qrun split (task-19, part A): the summary and excerpt parsers moved from qrun to qrun_parts.

Pure move: every name qrun had is still importable from qrun (re-exported), the moved group keeps its
behaviour (pins on summary, ruff summary and generic excerpts), and both modules stay under 500 lines.
"""

import os
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import qrun
import qrun_parts

MOVED_CONSTANTS = (
    "NODE_KEY",
    "CARGO_RES",
    "PYTEST",
    "UNITTEST_RAN",
    "UNITTEST_END",
    "UNITTEST_SKIP",
    "ENV_FAIL_ON_SKIP",
    "FAILWORD",
    "RUFF_FOUND",
    "RUFF_KEEP",
)
MOVED_FUNCTIONS = (
    "_node_summary",
    "_cargo_summary",
    "_pytest_summary",
    "_ruff_summary",
    "_unittest_summary",
    "summary",
    "_node_failing_blocks",
    "_node_block_keep",
    "_node_tap_excerpts",
    "node_excerpts",
    "_cargo_stdout_blocks",
    "_cargo_failure_names",
    "cargo_excerpts",
    "generic_excerpts",
)
KEPT_IN_QRUN = ("ANSI", "PR_SET_CHILD_SUBREAPER", "KILL_ROUNDS", "REAP_S", "ruff_excerpts", "_failure_excerpts", "_run_in", "_report_fail", "main")


class QrunSplitTest(unittest.TestCase):
    def test_every_name_is_still_importable_from_qrun(self):
        for name in MOVED_CONSTANTS + MOVED_FUNCTIONS + KEPT_IN_QRUN:
            with self.subTest(name):
                self.assertTrue(hasattr(qrun, name), name)

    def test_moved_names_are_the_same_objects_in_qrun_parts(self):
        for name in MOVED_CONSTANTS + MOVED_FUNCTIONS:
            with self.subTest(name):
                self.assertIs(getattr(qrun, name), getattr(qrun_parts, name))

    def test_summary_of_a_pytest_run_is_unchanged(self):
        lines = ["collected 3 items", "FAILED tests/test_x.py::test_a - AssertionError", "=== 1 failed, 2 passed in 0.12s ===", "E   assert 1 == 2"]
        self.assertEqual(qrun.summary(lines), ("pytest: 1 failed, 2 passed", 3, 0))

    def test_ruff_summary_counts_the_closing_line_unchanged(self):
        self.assertEqual(qrun._ruff_summary(["Found 3 errors.", "x"]), ("ruff: 3 findings", 3, 0))

    def test_generic_excerpts_keep_the_failure_lines_unchanged(self):
        self.assertEqual(qrun.generic_excerpts(["a", "ok", "FAIL here", "b"]), ["ok", "FAIL here"])

    def test_both_modules_stay_under_500_lines(self):
        for path in (Path(TOOLS) / "qrun.py", Path(TOOLS) / "qrun_parts.py"):
            with self.subTest(path.name):
                self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 500)


if __name__ == "__main__":
    unittest.main()
