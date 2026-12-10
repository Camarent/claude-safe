"""plan_check_task.check_test_refs: the test scan skips job worktrees (.wt), virtualenvs (.venv, .uv) and the other output dirs; a test under tests/ still counts."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task
from pipeline.configuration import PLAN_TEST_SCAN_SKIP_DIRS

TASK_ID = "fixture-task"
TASK_TEXT = "# fixture-task: add `helper_x` to the loader\nPredicted paths: src/a.py\nDone: `helper_x` exists.\n"
STALE_TEST = "def test_it():\n    helper_x()\n"


class ScanSkipTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(os.path.join(self.repo, "src"))
        with open(os.path.join(self.repo, "src", "a.py"), "w", encoding="utf-8") as f:
            f.write("def helper_x():\n    pass\n")
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        with open(os.path.join(self.d, TASK_ID + ".md"), "w", encoding="utf-8") as f:
            f.write(TASK_TEXT)

    def write_test(self, rel):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(STALE_TEST)

    def test_skip_dirs_name_the_output_dirs(self):
        for name in (".wt", ".venv", ".uv", ".git", "node_modules", "__pycache__"):
            self.assertIn(name, PLAN_TEST_SCAN_SKIP_DIRS)

    def test_test_under_skipped_dirs_is_not_a_problem(self):
        self.write_test(os.path.join(".wt", "x", "tests", "test_wt.py"))
        self.write_test(os.path.join(".venv", "lib", "tests", "test_venv.py"))
        self.write_test(os.path.join(".uv", "cache", "tests", "test_uv.py"))
        self.assertEqual(plan_check_task.check_test_refs(self.d, TASK_ID, self.repo), [])

    def test_test_under_tests_still_a_problem(self):
        self.write_test(os.path.join("tests", "test_real.py"))
        self.write_test(os.path.join(".wt", "x", "tests", "test_wt.py"))
        probs = plan_check_task.check_test_refs(self.d, TASK_ID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertIn("tests/test_real.py", probs[0])
