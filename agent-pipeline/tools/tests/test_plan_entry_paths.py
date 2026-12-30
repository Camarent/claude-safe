"""plan_entry_paths: an `Affected tests:` entry is one test file path that exists or is a stage Predicted path; a report task's Test line names its work-folder or git-ignored Outputs path by the absolute path."""

import inspect
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_affected_set, plan_check_stage, plan_entry_paths, plan_problem
from pipeline.configuration.pipeline_src import PIPELINE_SRC_DIR
from tests.support.project import set_source_root
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
PREDICTED = "src/other.py"
PREFIX = "affected-entry:"


class AffectedEntryTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)
        self.d = tracked_mkdtemp()
        Path(self.repo, "tests").mkdir()
        Path(self.repo, "tests", "test_engine.py").write_text("x = 1\n", encoding="utf-8")
        Path(self.repo, "tests", "conftest.py").write_text("x = 1\n", encoding="utf-8")
        Path(self.repo, "src").mkdir()
        Path(self.repo, "src", "engine.py").write_text("x = 1\n", encoding="utf-8")

    def task(self, affected, stage=(PREDICTED,)):
        text = f"Predicted paths: {PREDICTED}\nAffected tests: {affected}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_entry_paths.check_affected_entries(self.d, TID, self.repo, list(stage))

    def test_existing_test_path_passes(self):
        self.assertEqual(self.task("tests/test_engine.py"), [])

    def test_none_and_empty_item_pass(self):
        self.assertEqual(self.task("none"), [])
        self.assertEqual(self.task("tests/test_engine.py,"), [])

    def test_prose_around_a_path_is_affected_entry_error(self):
        probs = self.task("see tests/test_engine.py")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX))
        self.assertIn("tests/test_engine.py", probs[0])

    def test_bare_name_not_in_repo_is_error(self):
        probs = self.task("test_gone.py")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX))

    def test_conftest_module_is_error(self):
        probs = self.task("tests/conftest.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("is a pytest conftest module", probs[0])

    def test_non_test_file_is_error(self):
        probs = self.task("src/engine.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("is not a test file", probs[0])

    def test_missing_path_in_no_predicted_path_is_error(self):
        probs = self.task("tests/test_gone.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("tests/test_gone.py", probs[0])

    def test_path_predicted_by_another_stage_task_passes(self):
        self.assertEqual(self.task("tests/test_new.py", stage=(PREDICTED, "tests/test_new.py")), [])

    def test_automatic_value_from_the_importers_helper_passes(self):
        # the planner writes the importers' list (test files only); the check must accept it as written
        root = Path(self.repo, PIPELINE_SRC_DIR, "tools")
        Path(root, "pipeline").mkdir(parents=True)
        Path(root, "pipeline", "plan_widget.py").write_text("x = 1\n", encoding="utf-8")
        tests = Path(root, "tests")
        tests.mkdir()
        Path(tests, "test_widget_a.py").write_text("from pipeline import plan_widget\n", encoding="utf-8")
        Path(tests, "test_widget_b.py").write_text("from pipeline import plan_widget\n", encoding="utf-8")
        auto = plan_affected_set.expected_tests(self.repo, [f"{PIPELINE_SRC_DIR}/tools/pipeline/plan_widget.py"])
        self.assertEqual(auto, ["test_widget_a.py", "test_widget_b.py"])
        self.assertEqual(self.task(",".join(auto)), [])


class ReportPathTest(unittest.TestCase):
    def setUp(self):
        self.ws = tracked_mkdtemp()
        self.d = os.path.join(self.ws, ".work", "stage-x")
        os.makedirs(self.d)
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)

    def task(self, outputs, test):
        text = f"Type: report\nOutputs: {outputs}\nTest: {test}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_entry_paths.report_path_problems(self.d, TID, self.repo)

    def test_work_folder_output_named_relative_gives_absolute_path(self):
        rel = ".work/stage-x/reports/r.md"
        probs = self.task(rel, f"test -s {rel}")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("report-path:"))
        self.assertIn(os.path.join(self.ws, rel), probs[0])

    def test_tracked_relative_output_passes(self):
        Path(self.repo, "out").mkdir()
        Path(self.repo, "out", "r.md").write_text("x\n", encoding="utf-8")
        self.assertEqual(self.task("out/r.md", "test -s out/r.md"), [])

    def test_git_ignored_output_named_relative_gives_absolute_path(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        Path(self.repo, ".gitignore").write_text("scratch/\n", encoding="utf-8")
        probs = self.task("scratch/r.md", "test -s scratch/r.md")
        self.assertEqual(len(probs), 1)
        self.assertIn(os.path.join(self.repo, "scratch", "r.md"), probs[0])

    def test_output_not_named_by_a_test_line_passes(self):
        self.assertEqual(self.task(".work/stage-x/reports/r.md", "none"), [])

    def test_code_task_is_not_checked(self):
        text = "Outputs: .work/stage-x/r.md\nTest: test -s .work/stage-x/r.md\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        self.assertEqual(plan_entry_paths.report_path_problems(self.d, TID, self.repo), [])


class KindsTest(unittest.TestCase):
    def test_both_kinds_are_errors(self):
        self.assertEqual(plan_problem.KIND_LEVELS["affected-entry"], plan_problem.ERROR)
        self.assertEqual(plan_problem.KIND_LEVELS["report-path"], plan_problem.ERROR)

    def test_both_checks_are_mounted_in_check_stage(self):
        src = inspect.getsource(plan_check_stage._task_file_problems)
        self.assertIn("check_affected_entries(", src)
        self.assertIn("report_path_problems(", src)


if __name__ == "__main__":
    unittest.main()
