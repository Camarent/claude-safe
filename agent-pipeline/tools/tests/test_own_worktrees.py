"""A linked worktree of the project itself (an agent or job checkout inside it) is no nested repo; its files still never count as changes of the project."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gate_record, merge_commit, worktree_base, worktree_marks
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

OWN = ".claude/worktrees/agent"


def _repo(path):
    git(os.path.dirname(path), "init", "-q", "-b", "master", path)
    git(path, "commit", "-q", "--allow-empty", "-m", "base")


class OwnWorktrees(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tracked_mkdtemp())
        self.repo = os.path.join(self.top, "repo")
        _repo(self.repo)
        git(self.repo, "worktree", "add", "-q", "-b", "agent", os.path.join(self.repo, OWN))

    def test_own_worktree_is_no_nested_repo(self):
        self.assertEqual(worktree_base.nested_repos(self.repo), [])

    def test_own_worktree_with_a_relative_gitdir_is_no_nested_repo(self):
        with open(os.path.join(self.repo, OWN, ".git"), "w", encoding="utf-8") as f:
            f.write("gitdir: ../../../.git/worktrees/agent\n")
        self.assertEqual(worktree_base.nested_repos(self.repo), [])

    def test_seen_from_a_linked_worktree_a_sibling_inside_it_is_no_nested_repo(self):
        inside = os.path.join(self.repo, OWN)
        git(self.repo, "worktree", "add", "-q", "-b", "job", os.path.join(inside, "job"))
        self.assertEqual(worktree_base.nested_repos(inside), [])

    def test_a_separate_repo_beside_it_is_still_nested(self):
        _repo(os.path.join(self.repo, "course"))
        self.assertEqual(worktree_base.nested_repos(self.repo), ["course"])

    def test_a_worktree_of_another_repo_is_nested(self):
        other = os.path.join(self.top, "other")
        _repo(other)
        git(other, "worktree", "add", "-q", "-b", "view", os.path.join(self.repo, "view"))
        self.assertEqual(worktree_base.nested_repos(self.repo), ["view"])

    def test_a_submodule_is_nested(self):
        other = os.path.join(self.top, "other")
        _repo(other)
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", other, "sub")
        self.assertEqual(worktree_base.nested_repos(self.repo), ["sub"])

    def test_an_own_worktree_git_does_not_ignore_leaves_the_project_clean(self):
        with open(os.path.join(self.repo, OWN, "edit.txt"), "w", encoding="utf-8") as f:
            f.write("work of another agent\n")
        self.assertEqual(worktree_marks.dirty_tree(self.repo, self.repo), [])
        self.assertEqual(worktree_marks.dirty_report(self.repo), "")
        self.assertEqual(merge_commit.dirty_paths(self.repo, []), [])
        self.assertIsNotNone(gate_record.tree_hash(self.repo))
