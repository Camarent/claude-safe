import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, pr_base, pr_release
from tests.support.tmpdirs import tracked_mkdtemp


def setUpModule():
    """git calls of pr_ops go through gitx; route gitx.run to pr_base.run as ["git", ...] (as test_release_steps does)."""
    patcher = mock.patch.object(gitx, "run", lambda repo, *a, timeout=60: pr_base.run(["git", *a], repo, timeout))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def tearDownModule():
    unittest.doModuleCleanups()  # runs the patcher stop from setUpModule (pytest does not run module cleanups itself)


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


class ReleaseNotesCase(unittest.TestCase):
    """A real tmp git repo in generic mode: master with VERSION 0.1.5, stage/s one feat commit ahead. Only gh and `git push` are faked."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.d = tracked_mkdtemp()
        self.cfg: dict[str, Any] = {
            "release": {
                "version_files": [{"path": "VERSION", "pattern": r"(?P<version>\d+\.\d+\.\d+)"}],
                "tag_pattern": "v{version}",
            },
            "branch_release": "master",
        }
        os.makedirs(f"{self.d}/.work/s")
        self.w(".work/s/TASKS.md", "pr-title: feat(release): add the thing\n")
        self.w("VERSION", "0.1.5\n")
        self.git("init", "-q", "-b", "master")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("checkout", "-q", "-b", "stage/s")
        self.w("FEATURE", "work\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "feat: stage work")

    def w(self, n, t):
        Path(self.d, n).write_text(t, encoding="utf-8")

    def git(self, *a):
        subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True)

    def rev(self, ref):
        return subprocess.run(["git", "-C", self.d, "rev-parse", ref], check=True, capture_output=True, text=True).stdout.strip()

    def tags(self):
        return subprocess.run(["git", "-C", self.d, "tag", "--list"], check=True, capture_output=True, text=True).stdout.split()

    def gh(self, table):
        self.calls: list = []
        real = pr_base.run

        def run(args, cwd=None, timeout=120):
            line = " ".join(args)
            if args[0] != "gh" and "push" not in args:
                return real(args, cwd, timeout)
            self.calls.append(line)
            for k, v in table.items():
                if line.startswith(k):
                    return v
            return R(0)

        p = mock.patch.object(pr_base, "run", side_effect=run)
        p.start()
        self.addCleanup(p.stop)

    def merged(self):
        sha = self.rev("stage/s")
        return {
            "gh pr view stage/s --json state": R(0, json.dumps({"state": "MERGED"})),
            "gh pr view stage/s --json mergeCommit": R(0, json.dumps({"mergeCommit": {"oid": sha}})),
            "gh release view": R(1),
        }

    def release(self):
        return pr_release.release(self.d, self.d, self.cfg, "s", "stage/s", True)

    def create_line(self):
        return [c for c in self.calls if c.startswith("gh release create")][0]


class StartTagTest(ReleaseNotesCase):
    def test_first_release_generates_notes_without_start_tag(self):
        self.gh(self.merged())
        self.release()
        self.assertEqual(self.create_line(), "gh release create v0.1.5 --verify-tag --title v0.1.5 --generate-notes")

    def test_previous_release_tag_is_the_notes_start_tag(self):
        self.git("tag", "v0.1.0", "master")
        self.gh(self.merged())
        self.release()
        self.assertTrue(self.create_line().endswith("--generate-notes --notes-start-tag v0.1.0"), self.create_line())

    def test_start_tag_follows_custom_tag_pattern_and_skips_other_tags(self):
        self.cfg["release"]["tag_pattern"] = "release-{version}"
        self.git("tag", "release-0.1.0", "master")
        self.git("tag", "v0.2.0", "master")  # not matched by the pattern
        self.gh(self.merged())
        self.release()
        self.assertTrue(self.create_line().endswith("--notes-start-tag release-0.1.0"), self.create_line())

    def test_release_script_project_keeps_notes_without_a_start_tag(self):
        """project-x releases through release_script: its generated notes stay as they were."""
        self.git("tag", "v0.1.0", "master")
        cfg = {**self.cfg, "release_script": "scripts/release/bump_version.sh"}
        self.assertIsNone(pr_release._previous_tag(self.d, cfg, "v0.1.5", "0.1.5"))

    def test_start_tag_sorts_versions_by_number(self):
        self.git("tag", "v0.1.0", "master")
        self.git("tag", "v0.9.0", "master")
        self.git("tag", "v0.10.0", "master")
        self.w("VERSION", "0.11.0\n")
        self.git("commit", "-qam", "bump to 0.11.0")
        self.gh(self.merged())
        self.release()
        self.assertTrue(self.create_line().endswith("--notes-start-tag v0.10.0"), self.create_line())

    def test_start_tag_skips_tags_newer_than_the_release(self):
        self.git("tag", "v0.1.0", "master")
        self.git("tag", "v0.2.0", "master")  # above the released 0.1.5: a backport must not start notes at it
        self.gh(self.merged())
        self.release()
        self.assertTrue(self.create_line().endswith("--notes-start-tag v0.1.0"), self.create_line())

    def test_no_start_tag_when_every_tag_is_newer_than_the_release(self):
        self.git("tag", "v0.2.0", "master")
        self.gh(self.merged())
        self.release()
        self.assertEqual(self.create_line(), "gh release create v0.1.5 --verify-tag --title v0.1.5 --generate-notes")


class ExtraWorkflowTest(ReleaseNotesCase):
    def test_missing_extra_workflow_blocks_before_tagging_or_pushing(self):
        self.cfg["release"]["extra_workflow"] = "release.yml"
        self.gh(self.merged())
        with self.assertRaisesRegex(pr_base.BlockedError, "is not a tracked file"):
            self.release()
        self.assertEqual(self.tags(), [])
        self.assertFalse([c for c in self.calls if "push" in c])

    def test_tracked_extra_workflow_is_named_in_the_release_note(self):
        self.cfg["release"]["extra_workflow"] = "release.yml"
        os.makedirs(f"{self.d}/.github/workflows")
        self.w(".github/workflows/release.yml", "on: push\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "ci: release workflow")
        sha = self.rev("stage/s")
        self.gh(self.merged())
        self.assertEqual(self.release(), f"released v0.1.5 on {sha[:8]}; the tag push starts .github/workflows/release.yml")
