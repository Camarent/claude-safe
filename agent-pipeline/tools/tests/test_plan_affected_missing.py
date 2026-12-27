"""plan_check_task.check_affected_missing: an `Affected tests:` path that is not in the repo and not a Predicted path is a plan error."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"


class AffectedMissingTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        Path(self.repo, "tests").mkdir()
        Path(self.repo, "tests", "test_engine.py").write_text("x = 1\n", encoding="utf-8")

    def task(self, affected, predicted="src/engine.py"):
        text = f"Predicted paths: {predicted}\nAffected tests: {affected}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_check_task.check_affected_missing(self.d, TID, self.repo)

    def test_missing_path_is_an_error(self):
        probs = self.task("tests/test_engine.py,tests/test_gone.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("tests/test_gone.py", probs[0])

    def test_existing_path_gives_no_error(self):
        self.assertEqual(self.task("tests/test_engine.py"), [])

    def test_predicted_path_gives_no_error(self):
        self.assertEqual(self.task("tests/test_new.py", predicted="tests/test_new.py"), [])

    def test_predicted_directory_covers_its_files(self):
        self.assertEqual(self.task("tests/new/test_a.py", predicted="tests/new/"), [])

    def test_bare_name_existing_under_tests_gives_no_error(self):
        self.assertEqual(self.task("test_engine.py"), [])

    def test_bare_name_missing_everywhere_is_an_error(self):
        probs = self.task("test_gone.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("test_gone.py", probs[0])

    def test_none_gives_no_error(self):
        self.assertEqual(self.task("none"), [])

    def test_none_with_prose_is_one_error(self):
        probs = self.task("none (no test imports it)")
        self.assertEqual(len(probs), 1)
        self.assertIn("none (no test imports it)", probs[0])

    def test_prose_around_a_path_is_one_error(self):
        probs = self.task("see tests/test_engine.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("tests/test_engine.py", probs[0])

    def test_conftest_is_one_error(self):
        Path(self.repo, "tests", "conftest.py").write_text("x = 1\n", encoding="utf-8")
        probs = self.task("tests/conftest.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("conftest.py", probs[0])

    def test_existing_non_test_module_is_one_error(self):
        Path(self.repo, "src").mkdir()
        Path(self.repo, "src", "engine.py").write_text("x = 1\n", encoding="utf-8")
        probs = self.task("src/engine.py", predicted="src/other.py")
        self.assertEqual(len(probs), 1)
        self.assertIn("src/engine.py", probs[0])

    def test_missing_path_is_reported_once_per_path(self):
        probs = self.task("tests/test_a_missing.py, tests/test_b_missing.py")
        self.assertEqual(len(probs), 2)
