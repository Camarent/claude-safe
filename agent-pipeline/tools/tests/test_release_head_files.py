"""The bump reads the version files at the release head and at the stage head; set_version changes every listed file or blocks."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, pr_base, pr_release
from pipeline.release_files import set_version
from tests.support.tmpdirs import tracked_mkdtemp

VERSION_FILE = {"path": "VERSION", "pattern": r"^(?P<version>\d+\.\d+\.\d+)$", "count": 1}
COPY_FILE = {"path": "COPY", "pattern": r"^v (?P<version>\d+\.\d+\.\d+)$", "count": 1}
LOCK_CFG = {
    "release": {
        "version_files": [
            {"path": "pyproject.toml", "pattern": r'^version = "(?P<version>[^"]+)"', "count": 1},
            {"path": "uv.lock", "pattern": r'name = "claude-safe-pipeline"\nversion = "(?P<version>[^"]+)"', "count": 1},
        ]
    },
    "branch_release": "master",
}
GENERIC_CFG = {"release": {"version_files": [VERSION_FILE, COPY_FILE]}, "branch_release": "master"}


def setUpModule():
    """git calls of pr_ops go through gitx; route gitx.run to a real git, as the release step tests do."""
    patcher = mock.patch.object(gitx, "run", lambda repo, *a, timeout=60: pr_base.run(["git", *a], repo, timeout))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def tearDownModule():
    unittest.doModuleCleanups()  # runs the patcher stop from setUpModule (pytest does not run module cleanups itself)


class BumpFromHeadFiles(unittest.TestCase):
    """master and stage/s both start at 0.1.5 in VERSION and COPY; each test then moves one branch's files."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.d = tracked_mkdtemp()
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
        return pr_release.version_bump(self.d, self.d, GENERIC_CFG, "s", "stage/s")

    def master_takes(self, version, copy_version):
        """Master gets its own files: VERSION at VERSION, COPY at COPY_VERSION, in one commit."""
        self.git("checkout", "-q", "master")
        self.w("VERSION", f"{version}\n")
        self.w("COPY", f"v {copy_version}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "chore(release): v" + version)
        self.git("checkout", "-q", "stage/s")

    def test_release_head_files_disagree_stage_files_agree_bumps_from_stage(self):
        self.master_takes("0.1.6", "0.1.5")  # master: VERSION and COPY disagree; the stage holds 0.1.5 in both
        note = self.bump()
        self.assertIn("patch bump v0.1.5 -> v0.1.6 (VERSION, COPY)", note)
        self.assertEqual((self.r("VERSION"), self.r("COPY")), ("0.1.6\n", "v 0.1.6\n"))

    def test_release_head_and_stage_files_disagree_still_blocks(self):
        self.git("checkout", "-q", "master")
        self.w("VERSION", "0.1.6\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "chore(release): v0.1.6")
        self.git("checkout", "-q", "stage/s")
        self.w("COPY", "v 0.1.4\n")  # the stage disagrees with itself
        self.git("add", "-A")
        self.git("commit", "-qm", "feat: stage copy drift")
        with self.assertRaisesRegex(pr_base.BlockedError, "version files disagree"):
            self.bump()
        self.assertEqual(self.r("VERSION"), "0.1.5\n")

    def test_lock_entry_of_the_project_pattern_is_bumped_and_committed_with_the_pyproject(self):
        lock_cfg = LOCK_CFG
        self.git("checkout", "-q", "master")  # both branches carry the two files at 0.1.5
        self.w("pyproject.toml", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\n')
        self.w("uv.lock", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\nsource = { virtual = "." }\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "chore(release): v0.1.5")
        self.git("checkout", "-q", "stage/s")
        self.w("pyproject.toml", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\n')
        self.w("uv.lock", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\nsource = { virtual = "." }\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "feat: lock files")
        note = pr_release.version_bump(self.d, self.d, lock_cfg, "s", "stage/s")
        self.assertIn("patch bump v0.1.5 -> v0.1.6 (pyproject.toml, uv.lock)", note)
        self.assertIn('version = "0.1.6"', self.r("uv.lock"))
        self.assertEqual(self.r("uv.lock").count('version = "0.1.6"'), 1)
        committed = subprocess.run(["git", "-C", self.d, "show", "--name-only", "--format=", "HEAD"], check=True, capture_output=True, text=True).stdout.split()
        self.assertIn("uv.lock", committed)

    def test_partial_bump_with_stale_lock_entry_is_completed(self):
        self.git("checkout", "-q", "master")
        self.w("pyproject.toml", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\n')
        self.w("uv.lock", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\nsource = { virtual = "." }\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "chore(release): v0.1.5")
        self.git("checkout", "-q", "stage/s")
        self.w("pyproject.toml", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\n')
        self.w("uv.lock", 'name = "claude-safe-pipeline"\nversion = "0.1.5"\nsource = { virtual = "." }\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "feat: lock files")
        self.w("pyproject.toml", 'name = "claude-safe-pipeline"\nversion = "0.1.6"\n')  # first bump wrote pyproject only
        self.git("add", "-A")
        self.git("commit", "-qm", "chore(release): v0.1.6")
        pr_release.version_bump(self.d, self.d, LOCK_CFG, "s", "stage/s")
        subject = subprocess.run(["git", "-C", self.d, "log", "-1", "--format=%s"], check=True, capture_output=True, text=True).stdout
        self.assertEqual(subject.strip(), "chore(release): v0.1.6 (complete version files)")
        self.assertIn('version = "0.1.6"', self.r("uv.lock"))
        committed = subprocess.run(["git", "-C", self.d, "show", "--name-only", "--format=", "HEAD"], check=True, capture_output=True, text=True).stdout.split()
        self.assertIn("uv.lock", committed)


class SetVersionEveryListedFile(unittest.TestCase):
    def setUp(self):
        tmp = tracked_mkdtemp()
        self.repo = tmp

    def w(self, n, t):
        Path(self.repo, n).write_text(t, encoding="utf-8")

    def r(self, n):
        return Path(self.repo, n).read_text(encoding="utf-8")

    def test_listed_file_holding_neither_old_nor_new_blocks_and_writes_nothing(self):
        self.w("VERSION", "0.1.5\n")
        self.w("COPY", "v 9.9.9\n")  # neither OLD nor NEW
        with self.assertRaisesRegex(pr_base.BlockedError, "COPY"):
            set_version(self.repo, GENERIC_CFG, "0.1.5", "0.1.6")
        self.assertEqual(self.r("VERSION"), "0.1.5\n")

    def test_lock_entry_of_the_project_pattern_is_set_with_the_pyproject(self):
        lock_pattern = r'name = "claude-safe-pipeline"\nversion = "(?P<version>[^"]+)"'
        cfg = {
            "release": {
                "version_files": [
                    {"path": "pyproject.toml", "pattern": r'^version = "(?P<version>[^"]+)"', "count": 1},
                    {"path": "uv.lock", "pattern": lock_pattern, "count": 1},
                ]
            }
        }
        self.w("pyproject.toml", 'version = "0.6.13"\n')
        self.w("uv.lock", 'name = "claude-safe-pipeline"\nversion = "0.6.13"\nsource = { virtual = "." }\n')
        changed = set_version(self.repo, cfg, "0.6.13", "0.6.14")
        self.assertEqual(changed, ["pyproject.toml", "uv.lock"])
        self.assertEqual(self.r("uv.lock"), 'name = "claude-safe-pipeline"\nversion = "0.6.14"\nsource = { virtual = "." }\n')

    def test_listed_file_already_at_new_is_not_changed_and_no_block(self):
        self.w("VERSION", "0.1.5\n")
        self.w("COPY", "v 0.1.6\n")  # already NEW
        changed = set_version(self.repo, GENERIC_CFG, "0.1.5", "0.1.6")
        self.assertEqual(changed, ["VERSION"])
        self.assertEqual(self.r("COPY"), "v 0.1.6\n")
