"""The throwaway project, home and worktree of the tests that start a real agent sandbox."""

import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from pipeline import agent_sandbox
from tests.support.tmpdirs import tracked_mkdtemp

GIT_ID = ("-c", "user.name=t", "-c", "user.email=t@example.com")
SESSION_ENV = {"PATH": "/usr/bin:/bin"}  # in place of the real environment: a run of these tests inside an agent session holds that session's report files


def git(where, *args):
    subprocess.run(["git", *GIT_ID, "-C", str(where), *args], check=True, capture_output=True)


class TreeCase(unittest.TestCase):
    """A project with a job worktree, a home of its own, another project beside it and a marker file outside of everything."""

    def setUp(self):
        self.root = Path(os.path.realpath(tracked_mkdtemp()))
        self.home, self.proj, self.other = self.root / "home", self.root / "proj", self.root / "other"
        self.scratch, self.reports, self.out = self.proj / ".work/s/tmp", self.proj / ".work/s/reports", self.root / "out"
        for d in (self.home / ".vibe", self.home / ".ssh", self.home / ".local/bin", self.scratch, self.reports, self.out, self.other):
            d.mkdir(parents=True)
        (self.home / ".vibe/.env").write_text("K=fake\n")
        (self.home / ".ssh/id").write_text("private\n")
        (self.home / ".gitconfig").write_text("[user]\n\tname = t\n\temail = t@example.com\n[credential]\n\thelper = private\n")
        home = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        home.start()
        self.addCleanup(home.stop)
        (self.root / "marker").write_text("outside\n")
        (self.proj / ".gitignore").write_text(".work/\n.wt/\n")
        (self.proj / "a.txt").write_text("needle\n")
        for repo in (self.proj, self.other):
            git(repo, "init", "-q", "-b", "master")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "--allow-empty", "-m", "init")
        self.worktree, self.gitdir = self.proj / ".wt/s/t/proj", self.proj / ".git/worktrees/proj"
        git(self.proj, "worktree", "add", "-q", "-b", "job/s-t", str(self.worktree))
        self.report = self.reports / "report-t.md"
        (self.proj / ".git/gate-runs.jsonl").touch()

    def box(self, **over):
        fields = {
            "cmd": ("true",),
            "worktree": str(self.worktree),
            "scratch": str(self.scratch),
            "outdir": str(self.out),
            "home": str(self.home),
            "reports": (str(self.report),),
            "read_dirs": (str(self.proj / ".work"),),
            "read_only": (str(self.home / ".vibe/.env"),),
            "path": f"{self.home}/.local/bin:/usr/bin:/bin",
        }
        return agent_sandbox.Box(**{**fields, **over})

    def mounted(self, **over):
        """-> {place: kind} of the sandbox command for the box."""
        with agent_sandbox.entered(self.box(**over)) as start:
            words = start.words
        kinds, i = {}, 1
        width = {"--ro-bind": 3, "--bind": 3, "--overlay-src": 2, "--overlay": 4, "--tmp-overlay": 2, "--tmpfs": 2}
        while words[i] != "--chdir":
            step = width.get(words[i], 1)
            if step > 1:
                kinds[words[i + step - 1]] = words[i]
            i += step
        return kinds
