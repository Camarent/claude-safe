"""plan_required_checks.check_required_checks: a task that edits a CI workflow warns when it drops a required check name or changes a matrix value; the setting is empty by default; an unrelated task gets nothing."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check
from pipeline.configuration import REQUIRED_CHECKS_WARN_PREFIX
from pipeline.plan_required_checks import check_required_checks

WORKFLOW = ".github/workflows/ci.yml"


class RequiredChecksTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(os.path.join(self.repo, ".github", "workflows"))
        with open(os.path.join(self.repo, WORKFLOW), "w", encoding="utf-8") as f:
            f.write("jobs:\n  style:\n    name: lint\n  test:\n    strategy:\n      matrix:\n        python: [3.11]\n")
        self.workspace = os.path.join(self.root, "ws")
        os.makedirs(self.workspace)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def set_required(self, names):
        with open(os.path.join(self.workspace, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({"required_checks": names}, f)

    def task(self, text):
        with open(os.path.join(self.d, "task-1.md"), "w", encoding="utf-8") as f:
            f.write(text)
        return check_required_checks(self.d, "task-1", self.repo, self.workspace)

    def test_renaming_a_required_check_warns(self):
        self.set_required(["lint"])
        probs = self.task(f"# T\nGoal: rename the style job\nPredicted paths: {WORKFLOW}\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith(REQUIRED_CHECKS_WARN_PREFIX + " task-1:"), probs[0])
        self.assertIn("`lint`", probs[0])

    def test_changing_a_matrix_value_warns_even_when_the_name_is_kept(self):
        self.set_required(["test"])
        probs = self.task(f"# T\nGoal: keep the test job, change the matrix to 3.12\nPredicted paths: {WORKFLOW}\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("changes a matrix value", probs[0])

    def test_keeping_the_name_without_a_matrix_change_is_quiet(self):
        self.set_required(["lint"])
        self.assertEqual(self.task(f"# T\nGoal: keep the lint job, add a comment\nPredicted paths: {WORKFLOW}\n"), [])

    def test_empty_setting_is_off(self):
        self.set_required([])
        self.assertEqual(self.task(f"# T\nGoal: rename the style job\nPredicted paths: {WORKFLOW}\n"), [])

    def test_a_substring_of_a_job_id_does_not_count_as_producing_the_check(self):
        self.set_required(["test"])
        with open(os.path.join(self.repo, WORKFLOW), "w", encoding="utf-8") as f:
            f.write("jobs:\n  pytest:\n    name: unit\n")
        self.assertEqual(self.task(f"# T\nGoal: rename the pytest job\nPredicted paths: {WORKFLOW}\n"), [])

    def test_a_task_text_substring_of_a_check_name_does_not_name_it(self):
        self.set_required(["test"])
        probs = self.task(f"# T\nGoal: rename the pytest job\nPredicted paths: {WORKFLOW}\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("does not name it", probs[0])

    def test_a_matrix_change_warns_only_for_the_job_that_holds_the_matrix(self):
        self.set_required(["lint", "test"])
        probs = self.task(f"# T\nGoal: keep the lint and test jobs, change the matrix to 3.12\nPredicted paths: {WORKFLOW}\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("`test`", probs[0])
        self.assertIn("changes a matrix value", probs[0])

    def test_unrelated_task_is_quiet(self):
        self.set_required(["lint"])
        os.makedirs(os.path.join(self.repo, "src"))
        with open(os.path.join(self.repo, "src", "app.py"), "w", encoding="utf-8") as f:
            f.write("# lint\n")
        self.assertEqual(self.task("# T\nGoal: change the matrix in the docs\nPredicted paths: src/app.py\n"), [])

    def test_warning_never_fails_the_task_file_check(self):
        self.set_required(["lint"])
        probs = self.task(f"# T\nGoal: rename the style job\nPredicted paths: {WORKFLOW}\n")
        self.assertEqual(plan_check.errors_of(probs), [])


if __name__ == "__main__":
    unittest.main()
