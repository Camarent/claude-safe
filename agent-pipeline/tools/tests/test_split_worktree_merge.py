"""Characterization pins for the worktree_merge split: every name the module had stays importable from it, the moved helpers keep their behaviour, and both modules stay under 500 lines."""

import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import worktree_merge

PKG = os.path.join(TOOLS, "pipeline")

NAMES = (
    "_GIT_VERSION",
    "SUBJECT",
    "PIPELINE_DIRS",
    "PATCH_CAP",
    "CONFLICT_HUNK_CHARS",
    "MERGED_MARKER",
    "MERGED_MIN_SHA",
    "MERGED_LEGACY",
    "_git_version",
    "_need_merge_tree",
    "_unmerged",
    "_base_deleted_all",
    "skip_blocker",
    "empty_job",
    "settled_job",
    "remove",
    "_log_forced",
    "_refuse_unmerged_removal",
    "_remove_worktrees",
    "_remove_state_files",
    "Conflict",
    "Blocked",
    "subject_ok",
    "_parts",
    "_untracked_skipped",
    "_dirty",
    "_plan_paths",
    "_names_repo",
    "touched_nested",
    "dirty_report",
    "_apply_modes",
    "_exec_new_shebang",
    "commit",
    "_save_patch",
    "_abs_tails",
    "_predicted",
    "_record_scope",
    "_conflict_hunks",
    "merge",
    "_driver_holder",
    "_check_merge_preconditions",
    "_commit_squash",
    "_job_heads",
    "_same_head",
    "marker_state",
    "marked_merged",
    "mark_merged",
    "is_merged",
    "diff",
    "clean",
    "review_marker",
    "review_begin",
    "review_reset",
    "review_pending",
    "list_wt",
)


class ImportableNames(unittest.TestCase):
    def test_every_name_importable_from_worktree_merge(self):
        missing = [n for n in NAMES if not hasattr(worktree_merge, n)]
        self.assertEqual(missing, [])


class SubjectOk(unittest.TestCase):
    def test_conventional_subject_accepted(self):
        self.assertTrue(worktree_merge.subject_ok("feat(tools): add x"))
        self.assertTrue(worktree_merge.subject_ok('Revert "feat(tools): add x"'))
        self.assertTrue(worktree_merge.subject_ok("fix: ok thing"))

    def test_bad_or_multiline_subject_refused(self):
        self.assertFalse(worktree_merge.subject_ok("bad subject"))
        self.assertFalse(worktree_merge.subject_ok("feat(tools): add x\nmore"))


class SameHead(unittest.TestCase):
    def test_abbreviated_and_full_shas(self):
        self.assertTrue(worktree_merge._same_head("abc1234", "abc1234def"))
        self.assertTrue(worktree_merge._same_head("abc1234def", "abc1234def"))

    def test_short_or_different_or_missing_refused(self):
        self.assertFalse(worktree_merge._same_head("abc12", "abc12xyz"))
        self.assertFalse(worktree_merge._same_head("abc1234x", "abc1234y"))
        self.assertFalse(worktree_merge._same_head(None, "abc1234"))
        self.assertFalse(worktree_merge._same_head("abc1234", ""))


class AbsTails(unittest.TestCase):
    def test_suffixes_longest_first(self):
        self.assertEqual(worktree_merge._abs_tails("/x/y/z"), ["x/y/z", "y/z"])


class MarkerStateFixtures(unittest.TestCase):
    """marker_state on a real marker file: layout and the job heads are stubbed, the file is not."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, ".wt", "stage", "task")
        self.marker = os.path.join(os.path.dirname(self.root), ".merged")
        os.makedirs(os.path.dirname(self.root))
        mod = sys.modules[worktree_merge.marker_state.__module__]
        layout = mock.patch.object(mod, "layout", return_value=({}, "repo", self.root, "job"))
        self.heads: dict[str, str] = {}
        heads = mock.patch.object(mod, "_job_heads", side_effect=lambda *_: self.heads)
        layout.start()
        heads.start()
        self.addCleanup(layout.stop)
        self.addCleanup(heads.stop)

    def _write(self, text):
        with open(self.marker, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_no_marker_is_none(self):
        self.assertEqual(worktree_merge.marker_state("a", "stage", "task"), "none")

    def test_legacy_marker_is_valid(self):
        self._write("1\n")
        self.assertEqual(worktree_merge.marker_state("a", "stage", "task"), "valid")

    def test_torn_marker_is_stale(self):
        self._write("{not json")
        self.assertEqual(worktree_merge.marker_state("a", "stage", "task"), "stale")

    def test_matching_heads_are_valid(self):
        self.heads = {".": "abcdef1234"}
        self._write('{".": "abcdef1234"}')
        self.assertEqual(worktree_merge.marker_state("a", "stage", "task"), "valid")

    def test_moved_head_is_stale(self):
        self.heads = {".": "fff9999xyz"}
        self._write('{".": "abc1234"}')
        self.assertEqual(worktree_merge.marker_state("a", "stage", "task"), "stale")

    def test_no_worktree_heads_is_stale(self):
        self.heads = {}
        self._write('{".": "abc1234"}')
        self.assertEqual(worktree_merge.marker_state("a", "stage", "task"), "stale")


class LineBudget(unittest.TestCase):
    def test_split_modules_under_500_lines(self):
        for name in ("worktree_merge.py", "worktree_marks.py"):
            with self.subTest(module=name), open(os.path.join(PKG, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), 500)


if __name__ == "__main__":
    unittest.main()
