"""plan_check_task.check_test_commands: a Test line naming a missing test path is a problem unless the plan creates it. plan_testrun.judge: a Test line killed at the step time limit is a problem that says to narrow it."""

import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task, plan_problem, plan_testrun

MISSING = "agent-pipeline/tools/tests/test_no_such_file.py"
TEST_LINE = f"Test: cs-qrun -- scripts/dev.sh pytest {MISSING}\n"


class MissingTestPathTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo)
        self.tasks = os.path.join(self.root, "tasks")
        os.makedirs(self.tasks)
        with open(os.path.join(self.tasks, "task-x.md"), "w", encoding="utf-8") as f:
            f.write("# task-x: t\nType: code\nPredicted paths: a.py\n" + TEST_LINE)

    def test_missing_test_path_names_the_path(self):
        probs = plan_check_task.check_test_commands(self.tasks, "task-x", self.repo, set())
        named = [p for p in probs if MISSING in p]
        self.assertTrue(named, probs)
        for p in named:
            self.assertEqual(plan_problem.level_mark(plan_problem.Problem.parse(p)), "error", p)

    def test_path_the_plan_creates_is_no_problem(self):
        probs = plan_check_task.check_test_commands(self.tasks, "task-x", self.repo, {MISSING})
        self.assertFalse(any(MISSING in p for p in probs), probs)


class TestTimeoutTest(unittest.TestCase):
    def test_timeout_exit_is_problem_naming_narrowing(self):
        msg = plan_testrun.judge("task-x", "scripts/dev.sh pytest big", plan_testrun.TEST_TIMEOUT_EXIT, "timed out")
        self.assertIn("exceeds the step time limit", msg)
        self.assertIn("narrow", msg)

    def test_run_timed_kills_at_gate_limit(self):
        # a background child holds the output pipe: killing only the shell would wait the full 30 s
        started = time.monotonic()
        code, out = plan_testrun.run_timed(os.getcwd(), "sleep 30 & sleep 30", timeout_s=1)
        elapsed = time.monotonic() - started
        self.assertEqual(code, plan_testrun.TEST_TIMEOUT_EXIT)
        self.assertIn("timed out after 1 s", out)
        self.assertLess(elapsed, 15)

    def test_run_timed_returns_exit_code(self):
        code, out = plan_testrun.run_timed(os.getcwd(), "echo ok")
        self.assertEqual(code, 0)
        self.assertIn("ok", out)


if __name__ == "__main__":
    unittest.main()
