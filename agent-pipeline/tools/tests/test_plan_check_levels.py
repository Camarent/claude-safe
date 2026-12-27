"""plan_problem.level_mark: a finding reads `error` when its kind is an error and `advisory` when it is a warning."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.plan_problem import KIND_LEVELS, WARN, Problem, level_mark


class LevelMarkTest(unittest.TestCase):
    def test_error_kind_is_marked_error(self):
        self.assertEqual(level_mark(Problem.parse("subprocess-env: task-3 is too early")), "error")

    def test_warning_kind_is_marked_advisory(self):
        self.assertEqual(level_mark(Problem.parse("size: task-3 plans many paths")), "advisory")

    def test_unknown_kind_is_marked_error(self):
        self.assertEqual(level_mark(Problem.parse("zzz-new: x")), "error")

    def test_mark_follows_the_table_when_a_kind_is_demoted_to_warning(self):
        # mutation: subprocess-env set to WARN in KIND_LEVELS; the mark must flip from error to advisory
        p = Problem.parse("subprocess-env: task-3 is too early")
        with mock.patch.dict(KIND_LEVELS, {"subprocess-env": WARN}):
            self.assertEqual(level_mark(p), "advisory")
        self.assertEqual(level_mark(p), "error")


if __name__ == "__main__":
    unittest.main()
