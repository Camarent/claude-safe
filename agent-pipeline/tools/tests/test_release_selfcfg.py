"""The repo's own `release` section in pipeline.json: it reads the real pyproject.toml and uv.lock versions, and the pattern ignores the decoy line."""

import copy
import json
import os
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, release_files
from pipeline.configuration import release_entries

CONFIG = "pipeline.json"
PYPROJECT = "pyproject.toml"


def find_root(start):
    """Walk up from START to the directory holding pipeline.json (the project root)."""
    path = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(path, CONFIG)):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            raise FileNotFoundError(f"{CONFIG} not found above {start}")
        path = parent


ROOT = find_root(os.path.dirname(os.path.abspath(__file__)))


def _repo_cfg():
    with open(os.path.join(ROOT, CONFIG), encoding="utf-8") as fh:
        return json.load(fh)


class SelfReleaseConfigTest(unittest.TestCase):
    def test_section_present_with_entries(self):
        section = release_entries(_repo_cfg())
        self.assertIsNotNone(section)
        self.assertEqual([e["path"] for e in section["version_files"]], ["pyproject.toml", "uv.lock"])
        self.assertEqual([e["count"] for e in section["version_files"]], [1, 1])

    def test_current_is_pyproject_version(self):
        with open(os.path.join(ROOT, PYPROJECT), "rb") as fh:
            expected = tomllib.load(fh)["project"]["version"]
        self.assertEqual(release_files.current(ROOT, _repo_cfg()), expected)

    def test_decoy_target_version_not_matched(self):
        # `target-version = "py311"` in pyproject.toml must not match the version pattern: count 1 holds.
        pyproject = _repo_cfg()["release"]["version_files"][0]
        with open(os.path.join(ROOT, PYPROJECT), encoding="utf-8") as fh:
            self.assertEqual(len(release_files._matches(fh.read(), pyproject)), 1)

    def test_unanchored_pattern_hits_decoy_and_blocks(self):
        # Mutation: drop the `^` anchor. The decoy `target-version = "py311"` then matches too, count 1 fails, Blocked.
        cfg = copy.deepcopy(_repo_cfg())
        cfg["release"]["version_files"][0]["pattern"] = 'version = "(?P<version>[^"]+)"'
        with self.assertRaisesRegex(pr_base.BlockedError, "expected count 1"):
            release_files.current(ROOT, cfg)


if __name__ == "__main__":
    unittest.main()
