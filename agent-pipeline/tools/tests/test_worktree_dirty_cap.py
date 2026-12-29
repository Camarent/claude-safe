import os
import sys
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import worktree_base, worktree_marks

# the cap as a literal on purpose: a changed DIRTY_PATHS_SHOWN must fail here, not follow the constant
SHOWN = 8


class DirtyReportCapTest(unittest.TestCase):
    """dirty_report names the first 8 dirty paths and counts the rest."""

    def _report(self, count):
        lines = [f" M f{i}" for i in range(count)]
        with mock.patch.object(worktree_base, "nested_repos", return_value=[]), mock.patch.object(worktree_marks, "dirty_tree", return_value=lines):
            return worktree_marks.dirty_report("/nonexistent-main")

    def test_names_every_path_up_to_the_cap(self):
        text = self._report(SHOWN)
        named = ", ".join(f"M f{i}" for i in range(SHOWN))
        self.assertIn(f": {named}. ", text)
        self.assertNotIn("more", text)

    def test_counts_the_paths_past_the_cap(self):
        text = self._report(SHOWN + 2)
        named = ", ".join(f"M f{i}" for i in range(SHOWN))
        self.assertIn(f": {named}, +2 more. ", text)


if __name__ == "__main__":
    unittest.main()
