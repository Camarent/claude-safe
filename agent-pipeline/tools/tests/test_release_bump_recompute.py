import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, pr_base, pr_release
from tests.support.tmpdirs import tracked_mkdtemp

FAKE_HOOK = """#!/usr/bin/env bash
# fake release_script: version lives in VERSION and in COPY (a second file), like package.json plus a manifest
case "$1" in
  current) if [ -n "${2:-}" ]; then git show "$2:VERSION"; else cat VERSION; fi ;;
  set) for f in VERSION COPY; do if grep -q "$2" $f; then sed -i "s/$2/$3/" $f; echo $f; fi; done ;;
esac
"""


def setUpModule():
    """git calls of pr_ops go through gitx; route gitx.run to a real git, as the release step tests do."""
    patcher = mock.patch.object(gitx, "run", lambda repo, *a, timeout=60: pr_base.run(["git", *a], repo, timeout))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def tearDownModule():
    unittest.doModuleCleanups()  # runs the patcher stop from setUpModule (pytest does not run module cleanups itself)


class RecomputeFromHead(unittest.TestCase):
    """master at 0.1.5; stage/s branches from it with one feature commit. master moves on in the tests to stand for another stage's merge."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.d = tracked_mkdtemp()
        self.cfg = {"release_script": "hook.sh", "branch_release": "master"}
        os.makedirs(f"{self.d}/.work/s")
        self.w("hook.sh", FAKE_HOOK)
        self.w("VERSION", "0.1.5\n")
        self.w("COPY", "v 0.1.5\n")
        self.git("init", "-q", "-b", "master")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-q", "-b", "stage/s")
        self.w("FEATURE", "work\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "feat: stage work")

    def w(self, n, t):
        Path(self.d, n).write_text(t, encoding="utf-8")

    def r(self, n):
        return Path(self.d, n).read_text(encoding="utf-8")

    def git(self, *a):
        subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True)

    def bump(self):
        return pr_release.version_bump(self.d, self.d, self.cfg, "s", "stage/s")

    def release_head_takes(self, version):
        """Another stage releases: master gets its own version bump commit."""
        self.git("checkout", "-q", "master")
        self.w("VERSION", f"{version}\n")
        self.w("COPY", f"v {version}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", f"chore(release): v{version}")
        self.git("checkout", "-q", "stage/s")

    def test_stage_planned_at_0_1_5_bumps_from_moved_head(self):
        self.release_head_takes("0.1.6")  # the release head moved after this stage was planned
        note = self.bump()
        self.assertIn("patch bump v0.1.5 -> v0.1.7 (VERSION, COPY)", note)
        self.assertEqual((self.r("VERSION"), self.r("COPY")), ("0.1.7\n", "v 0.1.7\n"))
        log = subprocess.run(["git", "-C", self.d, "log", "-1", "--format=%s"], check=True, capture_output=True, text=True).stdout
        self.assertEqual(log.strip(), "chore(release): v0.1.7")

    def test_stage_bumped_before_head_moved_is_rebased_and_idempotent(self):
        self.assertIn("patch bump v0.1.5 -> v0.1.6", self.bump())  # the stage's own bump, head still 0.1.5
        self.release_head_takes("0.1.6")  # now another stage takes 0.1.6 on master
        self.assertIn("patch bump v0.1.6 -> v0.1.7", self.bump())
        self.assertEqual(self.r("VERSION"), "0.1.7\n")
        self.assertIn("already at v0.1.7", self.bump())  # running again changes nothing
        self.assertEqual(self.r("VERSION"), "0.1.7\n")

    def test_decoy_no_head_change_keeps_the_completed_path(self):
        self.assertIn("patch bump v0.1.5 -> v0.1.6", self.bump())
        self.assertIn("already at v0.1.6", self.bump())
        self.assertEqual(self.r("VERSION"), "0.1.6\n")
