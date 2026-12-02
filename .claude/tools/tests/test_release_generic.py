import os
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_ops
from tests.support.tmpdirs import tracked_mkdtemp

_GIT_ROUTE: Any

RELEASE_SECTION: dict[str, Any] = {"version_files": [{"path": "VERSION", "pattern": r"^(?P<version>\d+\.\d+\.\d+)$"}]}


def setUpModule():
    """git calls of pr_ops go through gitx; route gitx.run to the real git (as in test_release_steps)."""
    global _GIT_ROUTE
    _GIT_ROUTE = mock.patch.object(pr_ops.gitx, "run", lambda repo, *a, timeout=60: pr_base._run(["git", *a], repo, timeout))
    _GIT_ROUTE.start()


def tearDownModule():
    _GIT_ROUTE.stop()


class GenericCase(unittest.TestCase):
    """A real tmp git repo with a `release` section (VERSION file) and no release_script: master at 0.1.5, stage/s one commit ahead."""

    def setUp(self):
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
        return pr_ops._version_bump(self.d, self.d, self.cfg, "s", "stage/s")

    def release(self):
        return pr_ops._release(self.d, self.d, self.cfg, "s", "stage/s", False)


class DueFromTitle(GenericCase):
    def test_feat_title_bumps_minor_and_commits_the_version(self):
        self.assertEqual(self.bump(), "minor bump v0.1.5 -> v0.2.0 (VERSION)")
        self.assertEqual(self.r("VERSION"), "0.2.0\n")
        self.assertEqual(self.out("log", "-1", "--format=%s"), "chore(release): v0.2.0")

    def test_fix_title_bumps_patch(self):
        self.set_title("fix: handle empty input")
        self.assertEqual(self.bump(), "patch bump v0.1.5 -> v0.1.6 (VERSION)")
        self.assertEqual(self.r("VERSION"), "0.1.6\n")

    def test_breaking_title_bumps_major(self):
        self.set_title("feat!: drop the old flag")
        self.assertEqual(self.bump(), "major bump v0.1.5 -> v1.0.0 (VERSION)")
        self.assertEqual(self.r("VERSION"), "1.0.0\n")

    def test_docs_title_is_not_release_worthy_and_commits_nothing(self):
        self.set_title("docs: fix the readme")
        head = self.rev("stage/s")
        self.assertEqual(self.bump(), "no release due: docs is not release-worthy")
        self.assertEqual(self.rev("stage/s"), head)

    def test_chore_title_creates_no_tag(self):
        self.set_title("chore: bump a dev tool")
        self.land()
        self.assertEqual(self.release(), "no release due: chore is not release-worthy")
        self.assertEqual(self.out("tag", "-l"), "")


class ExplicitLevel(GenericCase):
    def test_tasks_release_line_raises_a_fix_to_major(self):
        self.set_title("fix: x", "release: major\n")
        self.assertEqual(self.bump(), "major bump v0.1.5 -> v1.0.0 (VERSION)")

    def test_tasks_release_line_cannot_lower_a_feat(self):
        self.set_title("feat: x", "release: patch\n")
        self.assertEqual(self.bump(), "minor bump v0.1.5 -> v0.2.0 (VERSION)")


class TagPattern(GenericCase):
    def test_custom_tag_pattern_tags_the_landed_commit(self):
        self.cfg["release"]["tag_pattern"] = "rel-{version}"
        self.land()
        note = self.release()
        self.assertEqual(note, f"tagged rel-0.1.5 on {self.rev('master')[:8]} (local-only repo, no release)")
        self.assertEqual(self.rev("rel-0.1.5^{commit}"), self.rev("master"))


class ScriptWins(GenericCase):
    def test_release_script_and_release_section_use_the_script(self):
        # docs title: generic mode would release nothing, so a bump here proves the script path ran
        self.set_title("docs: x")
        self.w(
            "hook.sh",
            '#!/usr/bin/env bash\ncase "$1" in\n  current) if [ -n "${2:-}" ]; then git show "$2:VERSION"; else cat VERSION; fi ;;\n  set) sed -i "s/$2/$3/" VERSION; echo VERSION ;;\nesac\n',
        )
        self.cfg["release_script"] = "hook.sh"
        self.assertEqual(self.bump(), "patch bump v0.1.5 -> v0.1.6 (VERSION)")
        self.assertEqual(self.r("VERSION"), "0.1.6\n")
