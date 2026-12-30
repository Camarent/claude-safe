"""worktree_refresh.pick_commits: trivial cherry-pick conflicts are resolved; a real conflict aborts and names the checkout commands."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, worktree_base, worktree_refresh

GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def _git(cwd, *args):
    subprocess.run([*GIT, "-C", cwd, *args], check=True, capture_output=True)


def _write(root, name, text):
    with open(os.path.join(root, name), "w", encoding="utf-8") as f:
        f.write(text)


class PickConflictTest(unittest.TestCase):
    def setUp(self):
        # the commits take their identity from the environment: the test does not depend on the host's git config
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "test"), ("EMAIL", "test@example.invalid"))}
        env_patch = mock.patch.dict(os.environ, ident)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q")
        _write(self.repo, "a.txt", "1\n2\n3\n4\n5\n6\n7\n8\n9\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        self.base = gitx.out(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        self.wt = os.path.join(self.d, "job", "repo")
        _git(self.repo, "worktree", "add", "-q", "-b", "job", self.wt)
        info = {"branch": "job", "root": self.wt, "base": self.base, "repos": {"repo": self.wt}}
        for name, value in (("live_job", info), ("layout", ({}, self.repo, self.wt, "job"))):
            p = mock.patch.object(worktree_base, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(worktree_base, "job_worktrees", return_value={"repo": self.wt})
        p.start()
        self.addCleanup(p.stop)

    def _job_commit(self, name, text):
        _write(self.wt, name, text)
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", f"job {name}")
        return gitx.out(self.wt, "rev-parse", "HEAD").strip()

    def _stage_commit(self, name, text):
        _write(self.repo, name, text)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", f"stage {name}")

    def test_a_conflict_in_the_second_repo_leaves_the_first_one_as_it_was(self):
        first = os.path.join(self.repo, "first")  # a repo of the same job whose branch rebases without a conflict
        os.makedirs(first)
        _git(first, "init", "-q", "-b", self.base)
        _write(first, "f.txt", "1\n")
        _git(first, "add", "-A")
        _git(first, "commit", "-q", "-m", "init")
        first_wt = os.path.join(self.d, "job", "first")
        _git(first, "worktree", "add", "-q", "-b", "job", first_wt)
        _write(first, "note.txt", "stage\n")
        _git(first, "add", "-A")
        _git(first, "commit", "-q", "-m", "stage")
        _write(first_wt, "own.txt", "job\n")
        _git(first_wt, "add", "-A")
        _git(first_wt, "commit", "-q", "-m", "job")
        self._job_commit("a.txt", "1\nJOB\n3\n4\n5\n6\n7\n8\n9\n")
        _write(self.repo, "a.txt", "1\nSTAGE\n3\n4\n5\n6\n7\n8\n9\n")
        _git(self.repo, "commit", "-q", "-am", "stage")
        paths = {"first": first_wt, "repo": self.wt}
        tips = {rel: gitx.out(path, "rev-parse", "HEAD") for rel, path in paths.items()}
        with mock.patch.object(worktree_base, "job_worktrees", return_value=paths):
            with self.assertRaises(worktree_refresh.RefreshConflictError):
                worktree_refresh.refresh(self.d, "s", "t")
            self.assertEqual({rel: gitx.out(path, "rev-parse", "HEAD") for rel, path in paths.items()}, tips)
            self.assertEqual([gitx.out(path, "status", "--porcelain") for path in paths.values()], ["", ""])
            _git(self.repo, "reset", "-q", "--hard", "HEAD~1")  # without the conflict the first repo is rebased
            self.assertEqual(worktree_refresh.refresh(self.d, "s", "t")["rebased"], ["first"])

    def test_a_file_the_conflicting_repo_set_aside_is_back_in_its_place(self):
        self._job_commit("a.txt", "1\nJOB\n3\n4\n5\n6\n7\n8\n9\n")
        self._stage_commit("a.txt", "1\nSTAGE\n3\n4\n5\n6\n7\n8\n9\n")
        self._stage_commit("new.txt", "STAGE\n")
        _write(self.wt, "new.txt", "JOB\n")
        with self.assertRaises(worktree_refresh.RefreshConflictError):
            worktree_refresh.refresh(self.d, "s", "t", discard=True)
        self.assertEqual(gitx.out(self.wt, "status", "--porcelain").strip(), "?? new.txt")

    def test_a_file_set_aside_for_an_undone_rebase_is_back_in_its_place(self):
        old = gitx.out(self.wt, "rev-parse", "HEAD").strip()
        self._stage_commit("new.txt", "STAGE\n")
        _write(self.wt, "new.txt", "JOB\n")
        aside = worktree_refresh._set_aside_colliding(self.wt, self.base)
        worktree_refresh._rebase_job(self.wt, "repo", self.base, "job")
        worktree_refresh._take_back([(self.wt, old, aside)])
        self.assertEqual(gitx.out(self.wt, "status", "--porcelain").strip(), "?? new.txt")
        with open(os.path.join(self.wt, "new.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "JOB\n")

    def test_two_sided_identical_new_file_is_resolved(self):
        # the job and the stage added the same new file: the pick leaves nothing to commit and is skipped
        sha = self._job_commit("new.txt", "N\n")
        self._stage_commit("new.txt", "N\n")
        stage_tip = gitx.out(self.repo, "rev-parse", "HEAD").strip()
        res = worktree_refresh.pick_commits(self.d, "s", "t", [sha])  # no RuntimeError
        self.assertEqual(res["picked"], [sha])
        self.assertEqual(gitx.out(self.wt, "rev-parse", "HEAD").strip(), stage_tip)
        self.assertEqual(gitx.out(self.wt, "status", "--porcelain").strip(), "")

    def test_identical_hunk_conflict_is_skipped(self):
        # the job and the stage made the same edit to an existing file: git reports the pick as failed with nothing unmerged; it is skipped
        sha = self._job_commit("a.txt", "1\nSAME\n3\n4\n5\n6\n7\n8\n9\n")
        self._stage_commit("a.txt", "1\nSAME\n3\n4\n5\n6\n7\n8\n9\n")
        stage_tip = gitx.out(self.repo, "rev-parse", "HEAD").strip()
        res = worktree_refresh.pick_commits(self.d, "s", "t", [sha])  # no RuntimeError
        self.assertEqual(res["picked"], [sha])
        self.assertEqual(gitx.out(self.wt, "rev-parse", "HEAD").strip(), stage_tip)
        self.assertEqual(gitx.out(self.wt, "status", "--porcelain").strip(), "")

    def test_real_conflict_on_non_ascii_name_is_named_unquoted(self):
        # git C-quotes such names without -z: the checkout command must carry the raw name
        name = "é.txt"
        sha = self._job_commit(name, "JOB\n")
        self._stage_commit(name, "STAGE\n")
        with self.assertRaises(RuntimeError) as cm:
            worktree_refresh.pick_commits(self.d, "s", "t", [sha])
        msg = str(cm.exception)
        self.assertIn(f"git -C {self.wt} checkout {sha} -- {name}", msg)
        self.assertNotIn("\\303", msg)

    def test_real_conflict_aborts_and_names_checkout_of_conflicting_file_only(self):
        # decoy: new.txt is added identically on both sides (trivial, not named); a.txt is edited differently (real conflict)
        _write(self.wt, "new.txt", "N\n")  # decoy, identical on the stage below
        sha = self._job_commit("a.txt", "1\nJOB\n3\n4\n5\n6\n7\n8\n9\n")  # one job commit: the decoy and the real edit
        self._stage_commit("new.txt", "N\n")
        self._stage_commit("a.txt", "1\nSTAGE\n3\n4\n5\n6\n7\n8\n9\n")
        with self.assertRaises(RuntimeError) as cm:
            worktree_refresh.pick_commits(self.d, "s", "t", [sha])
        msg = str(cm.exception)
        self.assertIn(f"git -C {self.wt} checkout {sha} -- a.txt", msg)
        self.assertNotIn("new.txt", msg)
        self.assertIn(f"back on its old tip {sha}", msg)  # the branch is back on its old tip, as before
        self.assertEqual(gitx.out(self.wt, "rev-parse", "HEAD").strip(), sha)
        self.assertEqual(gitx.out(self.wt, "status", "--porcelain").strip(), "")

    def test_conflicting_file_with_space_is_shell_quoted(self):
        _write(self.wt, "my file.txt", "1\n2\n3\n")
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "job base")
        base_sha = gitx.out(self.wt, "rev-parse", "HEAD").strip()
        _write(self.repo, "my file.txt", "1\n2\n3\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "stage same")
        sha = self._job_commit("my file.txt", "1\nJOB\n3\n")
        self._stage_commit("my file.txt", "1\nSTAGE\n3\n")
        with self.assertRaises(RuntimeError) as cm:
            worktree_refresh.pick_commits(self.d, "s", "t", [base_sha, sha])
        self.assertIn("-- 'my file.txt'", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
