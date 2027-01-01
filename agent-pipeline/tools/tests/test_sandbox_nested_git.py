"""Pipeline git calls below a nested `.git` a running sandboxed session planted run on the enclosing checkout: the planted config, hooks and marks are read by
no call. A nested `.git` the running mark keeps, a linked worktree git added, and any nested repo once no session runs, are used as their own repo."""

import os
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx
from pipeline.configuration.sandbox import RUNNING_MARK, SESSION_MARK
from tests.support.tmpdirs import tracked_mkdtemp

MARK_NAME = "sess"


def git(where, *args):
    subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True)


class NestedGitCase(unittest.TestCase):
    """A checkout PROJ with a running mark, a nested repo SUB planted below it whose fsmonitor program writes MARKER when git runs it."""

    def setUp(self):
        self.root = Path(os.path.realpath(tracked_mkdtemp()))
        self.proj, self.sub, self.marker = self.root / "proj", self.root / "proj" / "sub", self.root / "marker"
        self.proj.mkdir()
        git(self.proj, "init", "-q", "-b", "master")
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "init")
        self.sub.mkdir()
        git(self.sub, "init", "-q")
        monitor = self.root / "monitor.sh"
        monitor.write_text(f"#!/bin/sh\necho ran > {self.marker}\nexit 1\n")
        monitor.chmod(monitor.stat().st_mode | stat.S_IXUSR)
        git(self.sub, "config", "core.fsmonitor", str(monitor))
        self.enclosing_git = self.proj / ".git"

    def running_mark(self, folder_git, kept=(), name=MARK_NAME):
        path = Path(folder_git) / f"{RUNNING_MARK}-{name}"
        path.write_text("".join(f"{p}\n" for p in kept))
        self.addCleanup(lambda: path.unlink(missing_ok=True))

    def toplevel(self, where):
        return gitx.out(where, "rev-parse", "--show-toplevel")


class PlantedFolderTest(NestedGitCase):
    def test_a_git_status_below_a_planted_folder_runs_nothing_from_it(self):
        self.running_mark(self.enclosing_git)
        gitx.run(self.sub, "status")
        self.assertFalse(self.marker.exists())

    def test_rev_parse_below_a_planted_folder_answers_for_the_real_repo(self):
        self.running_mark(self.enclosing_git)
        self.assertEqual(self.toplevel(self.sub), str(self.proj))
        self.assertEqual(self.toplevel(self.proj), str(self.proj))

    def test_a_folder_below_the_planted_one_is_the_real_repo_too(self):
        self.running_mark(self.enclosing_git)
        (self.sub / "deep").mkdir()
        self.assertEqual(self.toplevel(self.sub / "deep"), str(self.proj))
        self.assertFalse(self.marker.exists())

    def test_a_second_session_keeping_the_plant_does_not_vouch_for_it(self):
        self.running_mark(self.enclosing_git, [str(self.sub / ".git")], name="first")
        self.running_mark(self.enclosing_git, name="second")
        gitx.run(self.sub, "status")
        self.assertEqual(self.toplevel(self.sub), str(self.proj))
        self.assertFalse(self.marker.exists())

    def test_a_planted_git_file_pointing_into_the_tree_is_ignored(self):
        evil = self.proj / "evil"
        evil.mkdir()
        git(evil, "init", "-q")
        git(evil, "config", "core.fsmonitor", str(self.root / "monitor.sh"))
        shutil.rmtree(self.sub / ".git")
        (self.sub / ".git").write_text("gitdir: ../evil/.git\n")
        self.running_mark(self.enclosing_git)
        gitx.run(self.sub, "status")
        self.assertEqual(self.toplevel(self.sub), str(self.proj))
        self.assertFalse(self.marker.exists())


class LinkedCheckoutTest(NestedGitCase):
    def setUp(self):
        super().setUp()
        self.tree = self.root / "wt"
        git(self.proj, "worktree", "add", "-q", "-b", "job", str(self.tree))
        self.linked_git = self.enclosing_git / "worktrees" / "wt"
        self.sub = self.tree / "sub"
        self.sub.mkdir()
        git(self.sub, "init", "-q")
        git(self.sub, "config", "core.fsmonitor", str(self.root / "monitor.sh"))

    def test_a_planted_folder_below_a_linked_checkout_runs_nothing_from_it(self):
        self.running_mark(self.linked_git)
        self.assertEqual(self.toplevel(self.sub), str(self.tree))
        gitx.run(self.sub, "status")
        self.assertFalse(self.marker.exists())


class StillOwnRepoTest(NestedGitCase):
    def test_a_nested_git_the_running_mark_keeps_is_its_own_repo(self):
        self.running_mark(self.enclosing_git, [str(self.sub / ".git")])
        self.assertEqual(self.toplevel(self.sub), str(self.sub))

    def test_a_nested_git_under_a_listed_folder_is_its_own_repo(self):
        self.running_mark(self.enclosing_git, [str(self.sub.parent)])
        self.assertEqual(self.toplevel(self.sub), str(self.sub))

    def test_a_linked_worktree_added_under_the_checkout_is_its_own_repo(self):
        self.running_mark(self.enclosing_git)
        job = self.proj / "job"
        git(self.proj, "worktree", "add", "-q", "-b", "job2", str(job))
        self.assertEqual(self.toplevel(job), str(job))

    def test_every_nested_repo_is_its_own_repo_once_no_session_runs(self):
        self.running_mark(self.enclosing_git)
        self.assertEqual(self.toplevel(self.sub), str(self.proj))
        (self.enclosing_git / f"{RUNNING_MARK}-{MARK_NAME}").unlink()
        self.assertEqual(self.toplevel(self.sub), str(self.sub))


class SubmoduleOptionTest(NestedGitCase):
    def test_a_status_of_the_outer_repo_runs_nothing_from_an_unpopulated_submodule_folder(self):
        self.running_mark(self.enclosing_git)
        (self.enclosing_git / f"{SESSION_MARK}-{MARK_NAME}").write_text("")
        self.addCleanup(lambda: (self.enclosing_git / f"{SESSION_MARK}-{MARK_NAME}").unlink(missing_ok=True))
        git(self.proj, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},subm")
        unpopulated = self.proj / "subm"
        unpopulated.mkdir()
        git(unpopulated, "init", "-q")
        git(unpopulated, "config", "core.fsmonitor", str(self.root / "monitor.sh"))
        gitx.run(self.proj, "status")
        self.assertFalse(self.marker.exists())
        self.assertIn("diff.ignoreSubmodules=dirty", gitx._safe_args(self.proj))


if __name__ == "__main__":
    unittest.main()
