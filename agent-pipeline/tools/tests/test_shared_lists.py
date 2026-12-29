"""Conflicts that only involve shared list files resolve by script at squash merge, rebase and cherry-pick (synthetic repos only)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, worktree_base, worktree_marks, worktree_merge, worktree_refresh
from pipeline.shared_lists import merged_list, resolve

GIT = ["git", "-c", "commit.gpgsign=false"]
LIST = ".ruff-baseline/X.txt"
HEAD_LINE = "# accepted hits\n"


def _key(name, n=1):
    return f"X\t{name}.py\tf\t{n}\n"


def _list(*names):
    return HEAD_LINE + "".join(map(_key, names))


class MergedListTest(unittest.TestCase):
    def test_deletions_of_either_side_win_and_additions_stay_sorted(self):
        got = merged_list(_list("a", "b", "c", "d"), _list("a", "c", "d", "e"), _list("aa", "a", "b", "d"))
        self.assertEqual(got, _list("a", "aa", "d", "e"))

    def test_two_counts_for_one_key_are_not_mechanical(self):
        self.assertIsNone(merged_list(HEAD_LINE + _key("a", 3), HEAD_LINE + _key("a", 2), HEAD_LINE + _key("a", 1)))

    def test_removed_file_with_no_line_left_is_removed(self):
        self.assertEqual(merged_list(_list("a", "b"), None, _list("a")), "")


class RepoCase(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "test"), ("EMAIL", "test@example.invalid"))}
        env_patch = mock.patch.dict(os.environ, ident)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.d = tempfile.mkdtemp(prefix="synthetic-shared-lists-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(self.repo, ".ruff-baseline"))
        self._git(self.repo, "init", "-q")
        self._commit(self.repo, {LIST: _list("a", "b", "c", "d"), "code.py": "x = 1\n"}, "init")
        self.base = gitx.out(self.repo, "rev-parse", "--abbrev-ref", "HEAD")
        self.wt = os.path.join(self.d, "job", "repo")
        self._git(self.repo, "worktree", "add", "-q", "-b", "job", self.wt)

    def _git(self, cwd, *args):
        subprocess.run([*GIT, "-C", cwd, *args], check=True, capture_output=True)

    def _commit(self, root, files, message):
        for name, text in files.items():
            with open(os.path.join(root, name), "w", encoding="utf-8") as f:
                f.write(text)
        self._git(root, "add", "-A")
        self._git(root, "commit", "-q", "-m", message)

    def _adjacent_deletions(self, stage_extra=None, job_extra=None):
        self._commit(self.wt, {LIST: _list("a", "c", "d"), **(job_extra or {})}, "fix: job")
        self._commit(self.repo, {LIST: _list("a", "b", "d"), **(stage_extra or {})}, "fix: stage")

    def _read(self, root):
        with open(os.path.join(root, LIST), encoding="utf-8") as f:
            return f.read()

    def _job_patches(self):
        info = {"branch": "job", "root": self.wt, "base": self.base, "repos": {"repo": self.wt}}
        for module, name, value in (
            (worktree_base, "live_job", info),
            (worktree_base, "layout", ({}, self.repo, self.wt, "job")),
            (worktree_base, "job_worktrees", {"repo": self.wt}),
            (worktree_marks, "is_merged", False),
        ):
            p = mock.patch.object(module, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)


class ResolveTest(RepoCase):
    def test_squash_merge_of_adjacent_deletions(self):
        self._adjacent_deletions()
        parts = [("", self.repo, self.wt)]
        with (
            mock.patch.object(worktree_marks, "task_parts", return_value=({}, "job", parts)),
            mock.patch.object(worktree_merge, "work_branch", return_value=self.base),
        ):
            self.assertEqual(worktree_merge.merge(self.d, "s", "t"), {".": "merged"})
        self.assertEqual(self._read(self.repo), _list("a", "d"))
        self.assertEqual(gitx.out(self.repo, "status", "--porcelain"), "")

    def test_a_code_conflict_beside_it_is_left_to_the_merger(self):
        self._adjacent_deletions(stage_extra={"code.py": "x = 2\n"}, job_extra={"code.py": "x = 3\n"})
        subprocess.run([*GIT, "-C", self.repo, "merge", "--squash", "job"], check=False, capture_output=True)
        self.assertFalse(resolve(self.repo))
        self.assertIn(LIST, gitx.out(self.repo, "diff", "--name-only", "--diff-filter=U"))

    def test_rebase_of_adjacent_deletions(self):
        self._adjacent_deletions()
        self._job_patches()
        self.assertEqual(worktree_refresh.refresh(self.d, "s", "t")["rebased"], ["repo"])
        self.assertEqual(self._read(self.wt), _list("a", "d"))

    def test_cherry_pick_of_adjacent_deletions(self):
        self._adjacent_deletions()
        self._job_patches()
        sha = gitx.out(self.wt, "rev-parse", "HEAD")
        self.assertEqual(worktree_refresh.pick_commits(self.d, "s", "t", [sha])["picked"], [sha])
        self.assertEqual(self._read(self.wt), _list("a", "d"))


if __name__ == "__main__":
    unittest.main()
