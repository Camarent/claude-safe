"""worktree_merge behaviour: conventional subject check, same-head check, absolute-path suffixes and marker_state on a real marker file."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree_merge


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


if __name__ == "__main__":
    unittest.main()
