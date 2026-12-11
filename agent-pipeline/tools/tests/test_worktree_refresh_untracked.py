"""worktree.refresh with discard: the dev's untracked files survive a retry, its tracked edits are reset."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, worktree, worktree_marks, worktree_merge, worktree_refresh

GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def _git(cwd, *args):
    subprocess.run([*GIT, "-C", cwd, *args], check=True, capture_output=True)


class RefreshUntrackedTest(unittest.TestCase):
    def setUp(self):
        # the rebase commits as the committer: give it an identity so the test does not depend on the host's global git config
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "test"), ("EMAIL", "test@example.invalid"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q")
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as f:
            f.write("a\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        self.base = gitx.out(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        self.wt = os.path.join(self.d, "job", "repo")
        _git(self.repo, "worktree", "add", "-q", "-b", "job", self.wt)
        # the main checkout moves on after the job was cut: the job branch must rebase
        with open(os.path.join(self.repo, "c.txt"), "w", encoding="utf-8") as f:
            f.write("c\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "main moves")
        info = {"branch": "job", "root": self.wt, "base": self.base, "repos": {"repo": self.wt}}
        patches = [
            mock.patch.object(worktree, "live_job", return_value=info),
            mock.patch.object(worktree, "layout", return_value=({}, self.repo, self.wt, "job")),
            mock.patch.object(worktree_merge, "layout", return_value=({}, self.repo, self.wt, "job")),
            mock.patch.object(worktree_refresh, "live_job", return_value=info),
            mock.patch.object(worktree_refresh, "layout", return_value=({}, self.repo, self.wt, "job")),
            mock.patch.object(worktree_marks, "layout", return_value=({}, self.repo, self.wt, "job")),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_untracked_file_survives_retry_refresh(self):  # the dev's new e2e file is not removed by a retry
        os.makedirs(os.path.join(self.wt, "e2e"))
        with open(os.path.join(self.wt, "e2e", "run.txt"), "w", encoding="utf-8") as f:
            f.write("dev work\n")
        worktree.refresh(self.d, "s", "t", discard=True)
        with open(os.path.join(self.wt, "e2e", "run.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "dev work\n")

    def test_untracked_file_that_base_adds_is_kept_under_backup_name(self):  # the base commits the same path: the rebase must not refuse on the dev's file
        os.makedirs(os.path.join(self.repo, "e2e"))
        with open(os.path.join(self.repo, "e2e", "run.txt"), "w", encoding="utf-8") as f:
            f.write("main work\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "main adds e2e")
        os.makedirs(os.path.join(self.wt, "e2e"))
        with open(os.path.join(self.wt, "e2e", "run.txt"), "w", encoding="utf-8") as f:
            f.write("dev work\n")
        res = worktree.refresh(self.d, "s", "t", discard=True)
        self.assertEqual(res["rebased"], ["repo"])
        with open(os.path.join(self.wt, "e2e", "run.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "main work\n")
        with open(os.path.join(self.wt, "e2e", "run.txt.dev-untracked"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "dev work\n")

    def test_tracked_edit_is_reset_on_retry_refresh(self):  # a tracked edit is still reset, the untracked file next to it stays
        with open(os.path.join(self.wt, "a.txt"), "w", encoding="utf-8") as f:
            f.write("edited\n")
        with open(os.path.join(self.wt, "new.txt"), "w", encoding="utf-8") as f:
            f.write("new\n")
        res = worktree.refresh(self.d, "s", "t", discard=True)
        with open(os.path.join(self.wt, "a.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "a\n")
        self.assertTrue(os.path.isfile(os.path.join(self.wt, "new.txt")))
        self.assertEqual(res["discarded"], ["repo: M a.txt"])


if __name__ == "__main__":
    unittest.main()
