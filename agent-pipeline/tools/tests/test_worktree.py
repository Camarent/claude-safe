"""worktree behaviour: doc-path check, requirement install steps, nested-repo wish from the brief, and the RefreshConflictError error type."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree, worktree_refresh
from pipeline.configuration import DOCS_WAVE_DIR


class IsDocPathTest(unittest.TestCase):
    def test_docs_wave_dir_is_a_doc_path(self):
        self.assertTrue(worktree_refresh._is_doc_path(DOCS_WAVE_DIR + "wave-1.md"))

    def test_source_file_is_not_a_doc_path(self):
        self.assertFalse(worktree_refresh._is_doc_path("src/app.py"))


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
