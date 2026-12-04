"""worktree split: every name stays importable from pipeline.worktree, the moved groups behave as before, and the split modules stay under 500 lines."""

import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import worktree
from pipeline.configuration import DOCS_WAVE_DIR

PKG = os.path.join(TOOLS, "pipeline")

# Top-level names of pipeline.worktree before the split (defs and classes, plus the names tests patch on it).
NAMES_BEFORE_SPLIT = (
    "RefreshConflict",
    "refresh",
    "pick_commits",
    "_skip_dirty",
    "_rebase_job",
    "_rebase_state",
    "_abort_rebase",
    "_is_doc_path",
    "_own_commits",
    "refresh_stale",
    "_seed_index",
    "_seed_build",
    "_copy_mtimes",
    "_requirement_steps",
    "_run_setup",
    "repair_env",
    "link_private",
    "_check_named_dirs",
    "_put_entry",
    "_early_entry",
    "_drop_entry",
    "_add_with_entry",
    "_add_nested",
    "add_repo",
    "_wants_nested",
    "create",
    "_claim_branch",
    "_seed_fresh",
    "_link_shared",
    "git",
    "layout",
    "live_job",
    "is_merged",
    "remove",
    "nested_repos",
    "work_branch",
    "_add",
)


class ReExportTest(unittest.TestCase):
    def test_every_name_importable_from_worktree(self):
        missing = [n for n in NAMES_BEFORE_SPLIT if not hasattr(worktree, n)]
        self.assertEqual(missing, [])


class LineCapTest(unittest.TestCase):
    def test_split_modules_under_500_lines(self):
        for name in ("worktree.py", "worktree_refresh.py", "worktree_setup.py"):
            with self.subTest(module=name), open(os.path.join(PKG, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), 500)


class IsDocPathTest(unittest.TestCase):
    def test_docs_wave_dir_is_a_doc_path(self):
        self.assertTrue(worktree._is_doc_path(DOCS_WAVE_DIR + "wave-1.md"))

    def test_source_file_is_not_a_doc_path(self):
        self.assertFalse(worktree._is_doc_path("src/app.py"))


class RequirementStepsTest(unittest.TestCase):
    def test_one_step_per_matched_file_in_glob_order_missing_glob_adds_none(self):
        with tempfile.TemporaryDirectory() as root:
            for name in ("requirements.txt", "dev.txt"):
                with open(os.path.join(root, name), "w", encoding="utf-8") as fh:
                    fh.write("")
            steps = worktree._requirement_steps(root, ["*.txt", "missing.txt"], "/venv/bin/python")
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
        err = worktree.RefreshConflict("rebase failed", ["a.py"], "/job", "master")
        self.assertIsInstance(err, RuntimeError)
        self.assertEqual(str(err), "rebase failed")
        self.assertEqual((err.files, err.path, err.base), (["a.py"], "/job", "master"))
        self.assertEqual(err.commits, [])
        self.assertFalse(err.rebasing)
        self.assertFalse(err.commits_unknown)


if __name__ == "__main__":
    unittest.main()
