"""The git side of the backlog.md loop in temp repos: the checkout state, park of leftover changes, and the fast-forward of the release branch."""

import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_git import BacklogGit
from pipeline.configuration import BACKLOG_WIP_SUBJECT
from tests.support.tmpdirs import tracked_mkdtemp

RELEASE = "main"
STAGE = "stage/feat"


def _git(cwd, *args) -> str:
    """git -C CWD ARGS -> stdout; raises when git fails."""
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def _identity(cwd) -> None:
    _git(cwd, "config", "user.name", "tester")
    _git(cwd, "config", "user.email", "tester@example.com")


class _Repo(unittest.TestCase):
    """A temp repo on the stage branch, cut from the release branch; HOME is a temp dir so no global git config is read."""

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"HOME": tracked_mkdtemp()}))
        self.repo = Path(tracked_mkdtemp()) / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", RELEASE)
        _identity(self.repo)
        (self.repo / "tracked.txt").write_text("v1\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")
        _git(self.repo, "switch", "-q", "-c", STAGE)

    def _status(self) -> str:
        return _git(self.repo, "status", "--porcelain")

    def _branch(self) -> str:
        return _git(self.repo, "rev-parse", "--abbrev-ref", "HEAD")


class StateTest(_Repo):
    def test_branch_is_the_current_branch(self):
        self.assertEqual(BacklogGit(self.repo, RELEASE).branch(), STAGE)

    def test_clean_checkout_is_not_dirty(self):
        self.assertFalse(BacklogGit(self.repo, RELEASE).is_dirty())

    def test_untracked_file_makes_checkout_dirty(self):
        (self.repo / "new.txt").write_text("new\n")
        self.assertTrue(BacklogGit(self.repo, RELEASE).is_dirty())


class ParkTest(_Repo):
    def test_park_commits_leftovers_on_stage_and_switches_to_release(self):
        (self.repo / "tracked.txt").write_text("v2\n")
        (self.repo / "new.txt").write_text("new\n")
        self.assertEqual(BacklogGit(self.repo, RELEASE).park(STAGE), "")
        self.assertEqual(self._branch(), RELEASE)
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v1\n")
        self.assertEqual(_git(self.repo, "show", f"{STAGE}:tracked.txt"), "v2")
        self.assertEqual(_git(self.repo, "show", f"{STAGE}:new.txt"), "new")
        self.assertEqual(_git(self.repo, "log", "-1", "--format=%s", STAGE), BACKLOG_WIP_SUBJECT)
        self.assertEqual(self._status(), "")

    def test_park_on_clean_stage_only_switches(self):
        self.assertEqual(BacklogGit(self.repo, RELEASE).park(STAGE), "")
        self.assertEqual(self._branch(), RELEASE)

    def test_park_on_foreign_branch_is_refused_and_changes_nothing(self):
        _git(self.repo, "switch", "-q", "-c", "owner")
        (self.repo / "credentials.json").write_text("secret\n")
        (self.repo / "tracked.txt").write_text("v2\n")
        before = self._status()
        head = _git(self.repo, "rev-parse", "HEAD")
        reason = BacklogGit(self.repo, RELEASE).park(STAGE)
        self.assertIn("is not the batch branch", reason)
        self.assertEqual(self._branch(), "owner")
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual((self.repo / "credentials.json").read_text(), "secret\n")
        self.assertEqual(self._status(), before)

    def test_park_on_release_with_changes_is_refused_and_changes_nothing(self):
        (self.repo / "tracked.txt").write_text("v2\n")
        _git(self.repo, "switch", "-q", RELEASE)
        before = self._status()
        reason = BacklogGit(self.repo, RELEASE).park(STAGE)
        self.assertIn("nothing saved", reason)
        self.assertEqual(self._branch(), RELEASE)
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v2\n")
        self.assertEqual(self._status(), before)

    def test_failed_commit_returns_reason_and_leaves_checkout_as_it_was(self):
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho refused by hook\nexit 1\n")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        (self.repo / "tracked.txt").write_text("v2\n")
        (self.repo / "new.txt").write_text("new\n")
        before = self._status()
        reason = BacklogGit(self.repo, RELEASE).park(STAGE)
        self.assertIn("refused by hook", reason)
        self.assertEqual(self._branch(), STAGE)
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v2\n")
        self.assertEqual((self.repo / "new.txt").read_text(), "new\n")
        self.assertEqual(self._status(), before)

    def test_failed_switch_undoes_the_save_and_changes_nothing(self):
        # The release branch checked out in a second worktree: git refuses the switch after the WIP commit.
        _git(self.repo, "worktree", "add", "-q", str(Path(tracked_mkdtemp()) / "other"), RELEASE)
        (self.repo / "tracked.txt").write_text("v2\n")
        (self.repo / "new.txt").write_text("new\n")
        before = self._status()
        stage_head = _git(self.repo, "rev-parse", STAGE)
        reason = BacklogGit(self.repo, RELEASE).park(STAGE)
        self.assertIn("already", reason)
        self.assertEqual(self._branch(), STAGE)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), stage_head)
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v2\n")
        self.assertEqual((self.repo / "new.txt").read_text(), "new\n")
        self.assertEqual(self._status(), before)

    def test_park_on_detached_head_with_changes_is_refused_and_changes_nothing(self):
        _git(self.repo, "switch", "-q", "--detach")
        (self.repo / "tracked.txt").write_text("v2\n")
        head = _git(self.repo, "rev-parse", "HEAD")
        before = self._status()
        reason = BacklogGit(self.repo, RELEASE).park(STAGE)
        self.assertIn("detached HEAD", reason)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v2\n")
        self.assertEqual(self._status(), before)

    def test_missing_release_branch_is_refused_before_any_change(self):
        (self.repo / "tracked.txt").write_text("v2\n")
        before = self._status()
        stage_head = _git(self.repo, "rev-parse", STAGE)
        reason = BacklogGit(self.repo, "no-such-branch").park(STAGE)
        self.assertIn("does not exist", reason)
        self.assertEqual(self._branch(), STAGE)
        self.assertEqual(self._status(), before)
        self.assertEqual(_git(self.repo, "rev-parse", STAGE), stage_head)


class _Origin(_Repo):
    """The repo on the release branch with a bare origin that holds its commits."""

    def setUp(self):
        super().setUp()
        self.origin = Path(tracked_mkdtemp()) / "origin.git"
        _git(self.repo, "switch", "-q", RELEASE)
        _git(Path(tracked_mkdtemp()), "init", "-q", "--bare", "-b", RELEASE, str(self.origin))
        _git(self.repo, "remote", "add", "origin", str(self.origin))
        _git(self.repo, "push", "-q", "origin", RELEASE)

    def _push_from_clone(self, text: str) -> None:
        """Commit TEXT to the release branch of the origin through a second clone."""
        clone = Path(tracked_mkdtemp()) / "clone"
        _git(Path(tracked_mkdtemp()), "clone", "-q", str(self.origin), str(clone))
        _identity(clone)
        (clone / "tracked.txt").write_text(text)
        _git(clone, "commit", "-q", "-am", "upstream")
        _git(clone, "push", "-q", "origin", RELEASE)


class UpdateReleaseTest(_Origin):
    def test_without_a_remote_it_does_nothing(self):
        _git(self.repo, "remote", "remove", "origin")
        head = _git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(BacklogGit(self.repo, RELEASE).update_release(), "")
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), head)

    def test_behind_release_branch_fast_forwards(self):
        self._push_from_clone("v2\n")
        self.assertEqual(BacklogGit(self.repo, RELEASE).update_release(), "")
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), _git(self.repo, "rev-parse", f"origin/{RELEASE}"))
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v2\n")

    def test_diverged_release_branch_is_refused_and_changes_nothing(self):
        (self.repo / "local.txt").write_text("local\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "local work")
        self._push_from_clone("v2\n")
        head = _git(self.repo, "rev-parse", "HEAD")
        reason = BacklogGit(self.repo, RELEASE).update_release()
        self.assertNotEqual(reason, "")
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual((self.repo / "tracked.txt").read_text(), "v1\n")

    def test_update_off_the_release_branch_is_refused(self):
        _git(self.repo, "switch", "-q", STAGE)
        head = _git(self.repo, "rev-parse", "HEAD")
        self.assertIn("not on the release branch", BacklogGit(self.repo, RELEASE).update_release())
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), head)


class UnmergedTest(_Repo):
    def _commit(self, name, text):
        (self.repo / name).write_text(text)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", name)

    def test_a_branch_counts_until_its_work_is_on_the_release_branch(self):
        git = BacklogGit(self.repo, RELEASE)
        self.assertFalse(git.has_unmerged("stage/none"))
        self.assertFalse(git.has_unmerged(STAGE))  # no commit of its own
        self._commit("work.txt", "one\n")
        self.assertTrue(git.has_unmerged(STAGE))
        _git(self.repo, "switch", "-q", RELEASE)
        _git(self.repo, "merge", "-q", "--squash", STAGE)
        _git(self.repo, "commit", "-q", "-m", "squash")
        self._commit("later.txt", "x\n")
        self.assertFalse(git.has_unmerged(STAGE))  # squash-merged: no ancestry, but nothing left to merge

    def test_a_squash_merged_branch_stays_merged_when_its_file_changes_later(self):
        git = BacklogGit(self.repo, RELEASE)
        self._commit("work.txt", "one\n")
        _git(self.repo, "switch", "-q", RELEASE)
        _git(self.repo, "merge", "-q", "--squash", STAGE)
        _git(self.repo, "commit", "-q", "-m", "squash")
        self._commit("work.txt", "two\n")
        self._commit("work.txt", "three\n")
        self.assertFalse(git.has_unmerged(STAGE))
        _git(self.repo, "switch", "-q", STAGE)
        self._commit("more.txt", "new work\n")  # work after the merge counts again
        self.assertTrue(git.has_unmerged(STAGE))

    def test_a_branch_that_conflicts_counts(self):
        self._commit("tracked.txt", "stage\n")
        _git(self.repo, "switch", "-q", RELEASE)
        self._commit("tracked.txt", "release\n")
        self.assertTrue(BacklogGit(self.repo, RELEASE).has_unmerged(STAGE))
        self.assertEqual(self._status(), "")
