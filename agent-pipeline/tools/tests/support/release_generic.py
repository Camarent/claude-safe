"""GenericCase: a real tmp git repo with a release section, for the version-bump and release tests."""

import os
import subprocess
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from pipeline import gitx, pr_base, pr_release
from tests.support.tmpdirs import tracked_mkdtemp

RELEASE_SECTION: dict[str, Any] = {"version_files": [{"path": "VERSION", "pattern": r"^(?P<version>\d+\.\d+\.\d+)$"}]}


class GenericCase(unittest.TestCase):
    """A real tmp git repo with a `release` section (VERSION file) and no release_script: master at 0.1.5, stage/s one commit ahead."""

    def setUp(self):
        # git calls of pr_ops go through gitx; route gitx.run to the real git.
        route = mock.patch.object(gitx, "run", lambda repo, *a, timeout=60: pr_base.run(["git", *a], repo, timeout))
        route.start()
        self.addCleanup(route.stop)
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.d = tracked_mkdtemp()
        self.cfg: dict[str, Any] = {"release": dict(RELEASE_SECTION), "branch_release": "master"}
        os.makedirs(f"{self.d}/.work/s")
        self.w("VERSION", "0.1.5\n")
        self.git("init", "-q", "-b", "master")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("checkout", "-q", "-b", "stage/s")
        self.w("FEATURE", "work\n")  # the stage must add something to master, else the bump is skipped
        self.git("add", "-A")
        self.git("commit", "-qm", "stage work")
        self.set_title("feat: add x")

    def w(self, n, t):
        Path(self.d, n).write_text(t, encoding="utf-8")

    def r(self, n):
        return Path(self.d, n).read_text(encoding="utf-8")

    def git(self, *a):
        subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True)

    def out(self, *a):
        return subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True, text=True).stdout.strip()

    def rev(self, ref):
        return self.out("rev-parse", ref)

    def set_title(self, title, body=""):
        self.w(".work/s/TASKS.md", f"pr-title: {title}\n{body}")

    def land(self):
        self.git("checkout", "-q", "master")
        self.git("merge", "-q", "--ff-only", "stage/s")

    def bump(self):
        return pr_release.version_bump(self.d, self.d, self.cfg, "s", "stage/s")

    def release(self):
        return pr_release.release(self.d, self.d, self.cfg, "s", "stage/s", False)
