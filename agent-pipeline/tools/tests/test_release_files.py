"""The version files of `release.version_files`: current() reads them, set_version() changes only the version group."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base
from pipeline.release_files import current, set_version

PYPROJECT_PATTERN = r'^version = "(?P<version>[^"]+)"'
LOCK_PATTERN = r'name = "mypkg"\nversion = "(?P<version>[^"]+)"'
PYPROJECT = '[project]\nname = "mypkg"\nversion = "1.2.3"\nrequires-python = ">=3.11"\n[tool.ruff]\ntarget-version = "0.1.0"\ndependencies = ["other==1.2.3"]\n'


def _cfg(*entries):
    return {"release": {"version_files": list(entries)}}


def _entry(path, pattern=PYPROJECT_PATTERN, count=1):
    return {"path": path, "pattern": pattern, "count": count}


class VersionFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name

    def _write(self, rel, text):
        path = Path(self.repo, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def _read(self, rel):
        return Path(self.repo, rel).read_bytes().decode("utf-8")

    def test_set_changes_only_version_group_and_keeps_decoys(self):
        self._write("pyproject.toml", PYPROJECT)
        changed = set_version(self.repo, _cfg(_entry("pyproject.toml")), "1.2.3", "1.2.4")
        self.assertEqual(changed, ["pyproject.toml"])
        self.assertEqual(self._read("pyproject.toml"), PYPROJECT.replace('version = "1.2.3"', 'version = "1.2.4"'))
        self.assertIn('target-version = "0.1.0"', self._read("pyproject.toml"))
        self.assertIn('"other==1.2.3"', self._read("pyproject.toml"))

    def test_current_reads_the_version_and_ignores_decoys(self):
        self._write("pyproject.toml", PYPROJECT)
        self.assertEqual(current(self.repo, _cfg(_entry("pyproject.toml"))), "1.2.3")

    def test_multiline_pattern_sets_only_the_matching_package(self):
        lock = '[[package]]\nname = "other"\nversion = "9.9.9"\n\n[[package]]\nname = "mypkg"\nversion = "1.2.3"\n'
        self._write("uv.lock", lock)
        cfg = _cfg(_entry("uv.lock", LOCK_PATTERN))
        set_version(self.repo, cfg, "1.2.3", "1.2.4")
        self.assertEqual(self._read("uv.lock"), lock.replace('mypkg"\nversion = "1.2.3"', 'mypkg"\nversion = "1.2.4"'))

    def test_count_two_sets_both_matches(self):
        text = '__version__ = "1.2.3"\n# old\n__version__ = "1.2.3"\n'
        self._write("pkg/__init__.py", text)
        cfg = _cfg(_entry("pkg/__init__.py", r'^__version__ = "(?P<version>[^"]+)"', count=2))
        set_version(self.repo, cfg, "1.2.3", "1.3.0")
        self.assertEqual(self._read("pkg/__init__.py"), text.replace("1.2.3", "1.3.0"))
        self.assertEqual(current(self.repo, cfg), "1.3.0")

    def test_count_mismatch_in_second_entry_writes_nothing(self):
        self._write("pyproject.toml", PYPROJECT)
        self._write("pkg/__init__.py", '__version__ = "1.2.3"\n__version__ = "1.2.3"\n')
        cfg = _cfg(
            _entry("pyproject.toml"),
            _entry("pkg/__init__.py", r'^__version__ = "(?P<version>[^"]+)"', count=1),
        )
        with self.assertRaises(pr_base.BlockedError):
            set_version(self.repo, cfg, "1.2.3", "1.2.4")
        self.assertEqual(self._read("pyproject.toml"), PYPROJECT)
        self.assertEqual(self._read("pkg/__init__.py"), '__version__ = "1.2.3"\n__version__ = "1.2.3"\n')

    def test_current_ref_reads_the_committed_version(self):
        self._write("pyproject.toml", PYPROJECT.replace("1.2.3", "1.0.0"))
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([*git[:3], "init", "-q"], check=True)
        subprocess.run([*git, "add", "pyproject.toml"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "release 1.0.0"], check=True)
        self._write("pyproject.toml", PYPROJECT.replace("1.2.3", "2.0.0"))
        cfg = _cfg(_entry("pyproject.toml"))
        self.assertEqual(current(self.repo, cfg, ref="HEAD"), "1.0.0")
        self.assertEqual(current(self.repo, cfg), "2.0.0")

    def test_non_semver_version_is_blocked(self):
        self._write("pyproject.toml", PYPROJECT.replace("1.2.3", "1.2"))
        with self.assertRaises(pr_base.BlockedError):
            current(self.repo, _cfg(_entry("pyproject.toml")))
        with self.assertRaises(pr_base.BlockedError):
            set_version(self.repo, _cfg(_entry("pyproject.toml")), "1.2.3", "1.2.4")

    def test_set_again_when_already_new_returns_empty_list(self):
        self._write("pyproject.toml", PYPROJECT)
        cfg = _cfg(_entry("pyproject.toml"))
        set_version(self.repo, cfg, "1.2.3", "1.2.4")
        self.assertEqual(set_version(self.repo, cfg, "1.2.3", "1.2.4"), [])
        self.assertEqual(current(self.repo, cfg), "1.2.4")

    def test_entries_disagreeing_is_blocked(self):
        self._write("pyproject.toml", PYPROJECT)
        self._write("pkg/__init__.py", '__version__ = "2.0.0"\n')
        cfg = _cfg(_entry("pyproject.toml"), _entry("pkg/__init__.py", r'^__version__ = "(?P<version>[^"]+)"'))
        with self.assertRaises(pr_base.BlockedError):
            current(self.repo, cfg)


if __name__ == "__main__":
    unittest.main()
