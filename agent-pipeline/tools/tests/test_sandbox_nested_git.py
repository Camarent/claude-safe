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
    """The outer repo of a session has an unpopulated submodule SUBM: a planted `.git` there runs MARKER when git status enters it."""

    def setUp(self):
        super().setUp()
        self.running_mark(self.enclosing_git)
        (self.enclosing_git / f"{SESSION_MARK}-{MARK_NAME}").write_text("")
        self.addCleanup(lambda: (self.enclosing_git / f"{SESSION_MARK}-{MARK_NAME}").unlink(missing_ok=True))
        self.unpopulated = self.proj / "subm"
        self.unpopulated.mkdir()
        git(self.unpopulated, "init", "-q")
        (self.unpopulated / "tracked").write_text("x\n")
        git(self.unpopulated, "add", "tracked")
        git(self.unpopulated, "commit", "-q", "-m", "sub")
        sub_head = subprocess.run(["git", "-C", str(self.unpopulated), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        git(self.proj, "update-index", "--add", "--cacheinfo", f"160000,{sub_head},subm")
        git(self.proj, "commit", "-q", "-m", "gitlink")
        git(self.unpopulated, "config", "filter.mark.clean", str(self.root / "monitor.sh"))
        (self.unpopulated / ".gitattributes").write_text("tracked filter=mark\n")
        (self.unpopulated / "tracked").write_text("y\n")  # same size: git hashes it to compare, which runs the clean filter

    def ignore_none_section(self, name):
        (self.proj / ".gitmodules").write_text(f'[submodule "{name}"]\n\tpath = subm\n\tignore = none\n')

    def test_a_status_of_the_outer_repo_runs_nothing_from_an_unpopulated_submodule_folder(self):
        """Two halves. The option half: diff.ignoreSubmodules=dirty is in the args gitx passes, checked by its own assertion, which turns red
        when the option is removed from SESSION_GIT_ARGS. The marker half: the session mark sets core.fsmonitor=false, which hides the
        planted monitor program; it proves only that setting, not the option."""
        self.ignore_none_section("subm")
        self.assertIn("diff.ignoreSubmodules=dirty", gitx._safe_args(self.proj))
        gitx.run(self.proj, "status")
        self.assertFalse(self.marker.exists())

    def test_a_submodule_section_named_otherwise_than_its_folder_runs_nothing_either(self):
        self.ignore_none_section("other")
        gitx.run(self.proj, "status")
        self.assertFalse(self.marker.exists())

    def test_a_section_name_with_a_space_or_an_equals_sign_is_overridden_too(self):
        for name in ("a b", "a=b"):
            with self.subTest(name=name):
                self.ignore_none_section(name)
                gitx.run(self.proj, "status")
                gitx.run_stream(self.proj, "diff", "--quiet")
                gitx.run_files(self.proj, "status")
                self.assertFalse(self.marker.exists())

    def test_the_safe_args_set_the_ignore_of_each_gitlink_path_and_of_each_section_name(self):
        self.ignore_none_section("other")
        args = gitx._safe_args(self.proj)
        self.assertIn("submodule.subm.ignore=dirty", args)
        self.assertIn("submodule.other.ignore=dirty", args)


if __name__ == "__main__":
    unittest.main()
