"""plan_collect.collect_problems: a pytest Test: line that collects zero tests is an error; a line that passes collection, or is not a pytest line, is not."""

import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_collect
from pipeline.configuration import PYTEST_COLLECT_FLAG, PYTEST_NO_TESTS_EXIT
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"  # one task id for every case; asserts use TID, not a literal


class ZeroTestsTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()

    def task(self, test_line):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# T\nGoal: g\nTest: {test_line}\n")

    def collect(self, test_line, code):
        self.task(test_line)
        done: mock.Mock = mock.Mock(spec=subprocess.CompletedProcess, returncode=code)
        with mock.patch.object(plan_collect.subprocess, "run", return_value=done) as run:
            probs = plan_collect.collect_problems(self.d, TID, self.repo)
        return probs, run

    def test_pytest_line_collecting_no_test_is_an_error(self):
        probs, run = self.collect("python3 -m pytest -k nothing_matches tests/test_a.py", PYTEST_NO_TESTS_EXIT)
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("selects zero tests", probs[0])
        self.assertIn(PYTEST_COLLECT_FLAG, run.call_args.args[0][-1])

    def test_pytest_line_collecting_tests_is_clean(self):
        probs, run = self.collect("python3 -m pytest tests/test_a.py", 0)
        self.assertEqual(probs, [])
        self.assertEqual(run.call_count, 1)

    def test_non_pytest_line_is_skipped_and_never_run(self):
        probs, run = self.collect("python3 -I agent-pipeline/tools/ptest.py test_a.py", PYTEST_NO_TESTS_EXIT)
        self.assertEqual(probs, [])
        run.assert_not_called()

    def test_pytest_word_in_arguments_is_not_a_pytest_line(self):
        probs, run = self.collect("python3 -I agent-pipeline/tools/ptest.py -k pytest", PYTEST_NO_TESTS_EXIT)
        self.assertEqual(probs, [])
        run.assert_not_called()

    def test_missing_repo_checkout_is_a_problem(self):
        self.task("python3 -m pytest tests/test_a.py")
        with mock.patch.object(plan_collect.subprocess, "run") as run:
            probs = plan_collect.collect_problems(self.d, TID, os.path.join(self.repo, "gone"))
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("cannot collect", probs[0])
        run.assert_not_called()

    def test_plan_check_reports_a_zero_test_line(self):
        self.task("python3 -m pytest -k nothing_matches tests/test_a.py")
        e = {"id": TID, "depends": [], "wave": 1}
        done = mock.Mock(spec=subprocess.CompletedProcess, returncode=PYTEST_NO_TESTS_EXIT)
        with mock.patch.object(plan_collect.subprocess, "run", return_value=done):
            probs = plan_check_stage._task_file_problems(self.d, e, [e], self.repo, [], None, set())
        self.assertTrue(any("selects zero tests" in p for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
