"""Pipeline git calls on a tree a sandboxed session could write run no program of that tree: not from a nested `.git` it planted (such a call runs on the
enclosing checkout) and not from a `.git` in a submodule folder. A nested repo that is none of the session's is used as its own repo."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import safeshell
from pipeline import fixer_report, gate_record, gitx, sandbox_git
from pipeline.configuration.gitbranch import release_branch
from pipeline.configuration.sandbox import RUNNING_MARK, SESSION_MARK
from tests.support.tmpdirs import tracked_mkdtemp

MARK_NAME = "sess"


def git(where, *args):
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True).stdout.strip()


class NestedGitCase(unittest.TestCase):
    """A checkout PROJ and a nested repo SUB below it whose fsmonitor program writes MARKER when git runs it."""

    def setUp(self):
        self.root = Path(os.path.realpath(tracked_mkdtemp()))
        ident = {f"GIT_{who}_{key}": "t" for who in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")}
        env = mock.patch.dict(os.environ, {**ident, "GIT_CONFIG_GLOBAL": os.devnull})
        env.start()
        self.addCleanup(env.stop)
        self.proj, self.sub, self.marker = self.root / "proj", self.root / "proj" / "sub", self.root / "marker"
        self.program = self.root / "program.sh"
        self.program.write_text(f"#!/bin/sh\necho ran > {self.marker}\ncat\n")
        self.program.chmod(0o755)
        self.proj.mkdir()
        git(self.proj, "init", "-q", "-b", "master")
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "init")
        self.plant(self.sub)
        self.enclosing_git = self.proj / ".git"

    def plant(self, folder):
        folder.mkdir(parents=True)
        git(folder, "init", "-q")
        git(folder, "config", "core.fsmonitor", str(self.program))

    def running_mark(self, folder_git, entries=(), folders=(), name=MARK_NAME):
        """The mark of a session that runs in this process until the test ends."""
        kept = [*((str(p), gitx.entry_identity(p)) for p in entries), *((str(p), None) for p in folders)]
        mark = sandbox_git._held_mark(str(folder_git / f"{RUNNING_MARK}-{name}"), json.dumps(kept))
        mark.__enter__()
        self.addCleanup(mark.__exit__, None, None, None)
        return mark

    def dead_mark(self):
        """The mark a driver left that was killed in a session: nobody holds its lock."""
        (self.enclosing_git / f"{RUNNING_MARK}-{MARK_NAME}").write_text("[]")

    def toplevel(self, where):
        return gitx.out(where, "rev-parse", "--show-toplevel")

    def assert_enclosing(self, where, checkout=None):
        """A call at WHERE answers for CHECKOUT and runs no program."""
        self.assertEqual(self.toplevel(where), str(checkout or self.proj))
        gitx.run(where, "status")
        self.assertFalse(self.marker.exists())


class PlantedFolderTest(NestedGitCase):
    def test_a_call_in_or_below_a_planted_folder_is_for_the_real_repo(self):
        self.running_mark(self.enclosing_git)
        (self.sub / "deep").mkdir()
        for where in (self.sub, self.sub / "deep", self.proj):
            with self.subTest(where):
                self.assert_enclosing(where)

    def test_a_second_session_keeping_the_plant_does_not_vouch_for_it(self):
        self.running_mark(self.enclosing_git, [self.sub / ".git"], name="first")
        self.running_mark(self.enclosing_git, name="second")
        self.assert_enclosing(self.sub)

    def test_the_release_branch_is_not_read_from_a_planted_folder(self):
        git(self.sub, "symbolic-ref", "HEAD", "refs/heads/planted")
        git(self.sub, "commit", "-q", "--allow-empty", "-m", "x")
        self.assertEqual(release_branch(str(self.sub), {}), "planted")
        self.running_mark(self.enclosing_git)
        self.assertEqual(release_branch(str(self.sub), {}), "master")

    def test_a_planted_git_file_pointing_into_the_tree_is_ignored(self):
        self.plant(self.proj / "evil")
        shutil.rmtree(self.sub / ".git")
        (self.sub / ".git").write_text("gitdir: ../evil/.git\n")
        self.running_mark(self.enclosing_git)
        self.assert_enclosing(self.sub)

    def test_a_planted_filter_and_a_planted_hook_do_not_run(self):
        (self.sub / "tracked").write_text("x\n")
        git(self.sub, "config", "--unset", "core.fsmonitor")
        git(self.sub, "config", "filter.mark.clean", str(self.program))
        (self.sub / ".gitattributes").write_text("tracked filter=mark\n")
        (self.sub / ".git/hooks/pre-commit").unlink(missing_ok=True)
        shutil.copy(self.program, self.sub / ".git/hooks/pre-commit")
        self.running_mark(self.enclosing_git)
        gate_record.tree_hash(str(self.proj))
        gitx.run(self.sub, "add", "tracked")
        gitx.run(self.sub, "commit", "-q", "-m", "x")
        self.assertFalse(self.marker.exists())

    def test_a_git_folder_put_in_the_place_of_a_kept_one_is_planted(self):
        kept = self.proj / "kept"
        kept.mkdir()
        git(kept, "init", "-q")
        self.running_mark(self.enclosing_git, [kept / ".git"])
        self.assertEqual(self.toplevel(kept), str(kept))
        kept.rename(self.proj / "moved")
        self.plant(kept)
        self.assert_enclosing(kept)

    def test_a_planted_folder_below_a_linked_checkout_runs_nothing_from_it(self):
        tree = self.root / "wt"
        git(self.proj, "worktree", "add", "-q", "-b", "job", str(tree))
        self.plant(tree / "sub")
        self.running_mark(self.enclosing_git / "worktrees" / "wt")
        self.assert_enclosing(tree / "sub", tree)


class StillOwnRepoTest(NestedGitCase):
    def test_a_nested_git_the_running_mark_keeps_is_its_own_repo(self):
        for kept in ({"entries": [self.sub / ".git"]}, {"folders": [self.sub.parent]}):
            with self.subTest(kept), contextlib.ExitStack() as held:
                entries = [(str(p), gitx.entry_identity(p)) for p in kept.get("entries", ())] + [(str(p), None) for p in kept.get("folders", ())]
                held.enter_context(sandbox_git._held_mark(str(self.enclosing_git / f"{RUNNING_MARK}-{MARK_NAME}"), json.dumps(entries)))
                self.assertEqual(self.toplevel(self.sub), str(self.sub))

    def test_a_linked_worktree_added_under_the_checkout_is_its_own_repo(self):
        self.running_mark(self.enclosing_git)
        job = self.proj / "job"
        git(self.proj, "worktree", "add", "-q", "-b", "job2", str(job))
        self.assertEqual(self.toplevel(job), str(job))

    def test_every_nested_repo_is_its_own_repo_once_no_session_runs(self):
        with sandbox_git._held_mark(str(self.enclosing_git / f"{RUNNING_MARK}-{MARK_NAME}"), "[]"):
            self.assertEqual(self.toplevel(self.sub), str(self.proj))
        self.assertEqual(self.toplevel(self.sub), str(self.sub))


class KilledDriverTest(NestedGitCase):
    """The session of a killed driver was never cleared: what it planted stays refused, a plain repo made later is its own."""

    def test_a_repo_made_later_is_its_own(self):
        self.dead_mark()
        later = self.proj / "later"
        later.mkdir()
        git(later, "init", "-q")
        git(later, "config", "user.name", "t")
        git(later, "remote", "add", "origin", "https://example.com/r.git")
        self.assertEqual(self.toplevel(later), str(later))

    def test_a_folder_that_could_run_a_program_stays_refused(self):
        self.dead_mark()
        self.assert_enclosing(self.sub)
        settings = ("config", "--file", str(self.sub / ".git/config"))
        git(self.root, *settings, "--unset", "core.fsmonitor")
        for key in ("filter.a b.clean", "core.hooksPath", "include.path", "core.worktree", "core.sshCommand", "remote.origin.uploadpack"):
            with self.subTest(key):
                git(self.root, *settings, key, "x")
                self.assertEqual(self.toplevel(self.sub), str(self.proj))
                git(self.root, *settings, "--unset", key)
        self.assertEqual(self.toplevel(self.sub), str(self.sub))
        shutil.copy(self.program, self.sub / ".git/hooks/pre-commit")
        self.assertEqual(self.toplevel(self.sub), str(self.proj))

    def test_a_later_session_does_not_keep_what_the_killed_one_planted(self):
        self.dead_mark()
        self.assertEqual(sandbox_git.keep([str(self.sub / ".git")], ["/closed"]), [("/closed", None)])


class SubmoduleCase(NestedGitCase):
    """After a session in PROJ: the submodule folder SUBM holds a `.git` whose filter writes MARKER when git looks for changes in there."""

    def setUp(self):
        super().setUp()
        (self.enclosing_git / f"{SESSION_MARK}-{MARK_NAME}").write_text("")
        self.subm = self.proj / "subm"
        self.subm.mkdir()
        git(self.subm, "init", "-q")
        (self.subm / "tracked").write_text("x\n")
        git(self.subm, "add", "tracked")
        git(self.subm, "commit", "-q", "-m", "sub")
        git(self.proj, "update-index", "--add", "--cacheinfo", f"160000,{git(self.subm, 'rev-parse', 'HEAD')},subm")
        shutil.rmtree(self.sub)

    def dirty(self):
        git(self.subm, "config", "filter.mark.clean", str(self.program))
        (self.subm / ".gitattributes").write_text("tracked filter=mark\n")
        (self.subm / "tracked").write_text("y\n")  # same size: git hashes it to compare, which runs the clean filter

    def modules(self, name, *lines):
        (self.proj / ".gitmodules").write_text(f'[submodule "{name}"]\n\tpath = subm\n' + "".join(f"\t{line}\n" for line in lines))


class SubmoduleProgramTest(SubmoduleCase):
    def setUp(self):
        super().setUp()
        self.running_mark(self.enclosing_git)
        self.dirty()

    def every_call(self):
        """Each way gitx starts git, with a command that looks for changes in submodules, and the callers that hash or list a tree."""
        for call in (
            lambda: gitx.run(self.proj, "status"),
            lambda: gitx.run(self.proj, "-c", "core.fileMode=false", "status", "--porcelain"),
            lambda: gitx.run(self.proj, "status", env={**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "c"}),
            lambda: gitx.run(self.proj, "diff", "HEAD"),
            lambda: gitx.run(self.proj, "add", "-A"),
            lambda: gitx.run(self.proj, "commit", "-q", "--allow-empty", "-a", "-m", "x"),
            lambda: gitx.run(self.proj, "stash"),
            lambda: gitx.run_stream(self.proj, "diff", "--quiet"),
            lambda: gitx.run_files(self.proj, "status"),
            lambda: gitx.raw_out(self.proj, "diff"),
            lambda: gate_record.tree_hash(str(self.proj)),
            lambda: gate_record.tree_state(str(self.proj)),
            lambda: fixer_report.uncommitted(["a"], self.proj),
        ):
            with contextlib.suppress(subprocess.CalledProcessError):
                call()
            self.assertFalse(self.marker.exists())

    def test_the_program_runs_in_a_git_call_without_the_settings(self):
        """Control: this plant is a real one."""
        self.modules("subm", "ignore = none")
        git(self.proj, "status")
        self.assertTrue(self.marker.exists())

    def test_no_call_runs_it_whatever_the_gitmodules_says(self):
        for name in ("subm", "other", "a b", "a=b", "a.b", 'q\\"q', "é", "A"):
            with self.subTest(name):
                self.modules(name, "ignore = none")
                self.every_call()

    def test_no_call_runs_it_for_a_name_that_is_no_utf8(self):
        (self.proj / ".gitmodules").write_bytes(b'[submodule "a\xff"]\n\tpath = subm\n\tignore = none\n')
        self.every_call()

    def test_no_call_runs_it_without_a_gitmodules_entry(self):
        self.every_call()

    def test_a_call_that_looks_into_submodules_fails_and_says_why(self):
        for args in (("status",), ("add", "-A"), ("diff",)):
            with self.subTest(args):
                done = gitx.run(self.proj, *args)
                self.assertNotEqual(done.returncode, 0)
        self.assertIn("sandboxed session planted", gitx.run(self.proj, "status").stderr)
        self.assertEqual(gitx.run(self.proj, "rev-parse", "HEAD").returncode, 0)

    def test_a_call_is_refused_the_submodules_when_git_cannot_list_them(self):
        """The submodule folder was there before the session, so only the failed listing can refuse it."""
        for mark in self.enclosing_git.glob(f"{RUNNING_MARK}*"):
            mark.unlink()
        self.running_mark(self.enclosing_git, [self.subm / ".git"])
        for failure in (subprocess.CalledProcessError(128, "git"), subprocess.TimeoutExpired("git", 1)):
            with self.subTest(failure), mock.patch.object(gitx, "submodules", side_effect=failure):
                done = gitx.run(self.proj, "status")
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("sandboxed session planted", done.stderr)
                self.assertFalse(self.marker.exists())

    def test_a_submodule_from_before_the_session_is_still_looked_into(self):
        git(self.subm, "config", "--unset", "filter.mark.clean")
        for mark in self.enclosing_git.glob(f"{RUNNING_MARK}*"):
            mark.unlink()
        self.running_mark(self.enclosing_git, [self.subm / ".git"])
        self.assertIn("AM subm", gitx.out(self.proj, "status", "--porcelain"))

    def test_no_call_runs_what_the_session_of_a_killed_driver_left_there(self):
        for mark in self.enclosing_git.glob(f"{RUNNING_MARK}*"):
            mark.unlink()
        self.dead_mark()
        self.every_call()


class ProjectIgnoreTest(SubmoduleCase):
    """The project's own settings for submodules count after a session as before it."""

    def setUp(self):
        super().setUp()
        self.modules("subm")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-q", "-m", "submodule")
        git(self.subm, "commit", "-q", "--allow-empty", "-m", "moved")

    def status(self):
        return gitx.out(self.proj, "status", "--porcelain", "--", "subm")

    def test_a_moved_submodule_is_seen(self):
        self.assertEqual(self.status(), " M subm")

    def test_ignore_all_of_the_project_stays(self):
        for key in ("submodule.subm.ignore", "diff.ignoreSubmodules"):
            with self.subTest(key):
                git(self.proj, "config", key, "all")
                self.assertEqual(self.status(), "")
                git(self.proj, "config", "--unset", key)
        self.modules("subm", "ignore = all")
        self.assertEqual(self.status(), "")


class SafeshellTest(NestedGitCase):
    def test_git_in_the_local_shell_reads_no_settings_file_of_the_tree(self):
        """The home of that shell is the tree: a `.gitconfig` there would count as the user's own."""
        (self.proj / ".gitattributes").write_text("*.txt diff=mark\n")
        (self.proj / "a.txt").write_text("x\n")
        git(self.proj, "add", ".gitattributes", "a.txt")
        git(self.proj, "commit", "-q", "-m", "a")
        (self.proj / ".gitconfig").write_text(f'[diff "mark"]\n\ttextconv = {self.program}\n')
        self.assertIn("a.txt", safeshell.run("git show HEAD", str(self.proj)))
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
