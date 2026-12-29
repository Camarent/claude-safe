"""worktree_base.nested_repos: a repo at the max nesting depth is found, one below it is not."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree_base
from tests.support.tmpdirs import tracked_mkdtemp


class NestedReposDepthTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()

    def _add_repo(self, rel):
        dot = os.path.join(self.repo, rel, ".git")
        os.makedirs(dot)
        with open(os.path.join(dot, "HEAD"), "w", encoding="utf-8") as f:
            f.write("ref: refs/heads/main\n")

    def test_repo_at_max_depth_is_found(self):
        rel = os.path.join("a", "b", "c")
        self._add_repo(rel)
        self.assertEqual(worktree_base.nested_repos(self.repo), [rel])

    def test_repo_below_max_depth_is_not_found(self):
        self._add_repo(os.path.join("a", "b", "c", "d"))
        self.assertEqual(worktree_base.nested_repos(self.repo), [])


if __name__ == "__main__":
    unittest.main()
