"""plan_rules.check_webtest_paths: a `Type: webtest` task fails the plan check when a Predicted path is missing from the repo (synthetic task files and repo dirs)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_rules

# task ids: asserts use these names, not literals (path-dependent check)
T1 = "task-1"


class WebtestPathsTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = os.path.join(td.name, "tasks")
        self.repo = os.path.join(td.name, "repo")
        os.makedirs(self.d)
        os.makedirs(os.path.join(self.repo, "ui"))
        with open(os.path.join(self.repo, "ui", "login.html"), "w", encoding="utf-8") as f:
            f.write("<html></html>\n")

    def task(self, text):
        with open(os.path.join(self.d, T1 + ".md"), "w", encoding="utf-8") as f:
            f.write(text)
        return plan_rules.check_webtest_paths(self.d, T1, self.repo)

    def test_webtest_with_missing_predicted_path_fails(self):
        out = self.task("# t\nType: webtest\nPredicted paths: ui/logn.html\n")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(f"webtest-path: {T1}"))
        self.assertIn("ui/logn.html", out[0])

    def test_webtest_with_existing_predicted_path_passes(self):
        self.assertEqual(self.task("# t\nType: webtest\nPredicted paths: ui/login.html\n"), [])

    def test_code_task_with_missing_predicted_path_is_unaffected(self):
        self.assertEqual(self.task("# t\nType: code\nPredicted paths: ui/logn.html\n"), [])

    def test_task_without_type_header_with_missing_path_is_unaffected(self):
        self.assertEqual(self.task("# t\nPredicted paths: ui/logn.html\n"), [])

    def test_empty_repo_argument_turns_the_check_off(self):
        self.task("# t\nType: webtest\nPredicted paths: ui/logn.html\n")
        self.assertEqual(plan_rules.check_webtest_paths(self.d, T1, ""), [])
