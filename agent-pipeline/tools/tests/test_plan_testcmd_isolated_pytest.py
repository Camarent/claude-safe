"""Isolated-pytest rule of the plan check: a Test: line that runs python -I -m pytest is an error (C1); the project runners and a -I run of another command pass (C2)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_problem, plan_testcmd

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
BAD_LINES = ("Test: python3 -I -m pytest tests/test_x.py", "Test: python -I -m pytest tests/test_x.py", "Test: python3 -I -q -m pytest tests/test_x.py")
GOOD_LINES = ("Test: python3 -I agent-pipeline/tools/ptest.py", "Test: scripts/dev.sh pytest tests/test_x.py", "Test: python3 -I -c \"print('-m pytest')\"")


class IsolatedPytest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = td.name
        self.repo = td.name

    def task(self, *lines):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: a.py\n" + "\n".join(lines) + "\n")

    # C1: a Test: line that runs python -I -m pytest is an error naming the project runner.

    def test_isolated_pytest_line_is_an_error_naming_the_runner(self):
        for line in BAD_LINES:
            self.task(line)
            got = plan_testcmd.check_isolated_pytest(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(plan_testcmd.ISOLATED_PYTEST_PREFIX), got[0])
            self.assertIn(plan_testcmd.ISOLATED_PYTEST_USE, got[0])
            self.assertIn("PYTHONPATH", got[0])
            self.assertEqual(plan_check.errors_of(got), got)

    def test_isolated_pytest_kind_is_an_error(self):
        self.assertEqual(plan_problem.KIND_LEVELS["isolated-pytest"], plan_problem.ERROR)

    # C2: the project runners and a -I run of another command pass, including a decoy that quotes -m pytest.

    def test_good_lines_pass(self):
        for line in GOOD_LINES:
            self.task(line)
            self.assertEqual(plan_testcmd.check_isolated_pytest(self.d, TID), [], line)

    def test_isolated_pytest_wired_into_task_file_problems(self):
        self.task(BAD_LINES[0])
        e = {"id": TID, "depends": [], "wave": 1}
        probs = plan_check_stage._task_file_problems(self.d, e, [e], self.repo, [], None, set())
        self.assertTrue(any(p.startswith(plan_testcmd.ISOLATED_PYTEST_PREFIX) for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
