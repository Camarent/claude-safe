"""worktree behaviour: doc-path check, requirement install steps, nested-repo wish from the brief, and the RefreshConflictError error type."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree, worktree_refresh, worktree_setup
from pipeline.configuration import DOCS_WAVE_DIR


class IsDocPathTest(unittest.TestCase):
    def test_docs_wave_dir_is_a_doc_path(self):
        self.assertTrue(worktree_refresh._is_doc_path(DOCS_WAVE_DIR + "wave-1.md"))

    def test_source_file_is_not_a_doc_path(self):
        self.assertFalse(worktree_refresh._is_doc_path("src/app.py"))


class RequirementStepsTest(unittest.TestCase):
    def test_one_step_per_matched_file_in_glob_order_missing_glob_adds_none(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("requirements.txt", "dev.txt"):
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write("")
            steps = worktree_setup._requirement_steps(root, ["*.txt", "missing.txt"], "/venv/bin/python")
        self.assertEqual([label for label, _ in steps], ["pip install -r dev.txt", "pip install -r requirements.txt"])
        self.assertEqual(steps[0][1], ["/venv/bin/python", "-m", "pip", "install", "-r", os.path.join(root, "dev.txt")])


class WantsNestedTest(unittest.TestCase):
    def test_brief_text_naming_the_repo_wants_it(self):
        with tempfile.TemporaryDirectory() as a_dir, tempfile.TemporaryDirectory() as root:
            self.assertTrue(worktree._wants_nested(a_dir, "stage", "task-1", root, "nested", "edit nested/ first"))

    def test_text_without_the_repo_does_not_want_it(self):
        with tempfile.TemporaryDirectory() as a_dir, tempfile.TemporaryDirectory() as root:
            self.assertFalse(worktree._wants_nested(a_dir, "stage", "task-1", root, "nested", "edit other/ only"))


class RefreshConflictTest(unittest.TestCase):
    def test_defaults_and_attributes(self):
        err = worktree_refresh.RefreshConflictError("rebase failed", ["a.py"], "/job", "master")
        self.assertIsInstance(err, RuntimeError)
        self.assertEqual(str(err), "rebase failed")
        self.assertEqual((err.files, err.path, err.base), (["a.py"], "/job", "master"))
        self.assertEqual(err.commits, [])
        self.assertFalse(err.rebasing)
        self.assertFalse(err.commits_unknown)


if __name__ == "__main__":
    unittest.main()
