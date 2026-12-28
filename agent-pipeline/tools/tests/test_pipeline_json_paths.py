"""Guard: every public_internal_paths prefix in pipeline.json matches a tracked file, or is git-ignored.

A prefix that matches nothing is stale: the public-words gate would never use it, and it hides a rename or a removed directory.
A prefix git ignores (for example .notes/) is kept on purpose, because ignored files are never tracked."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools dir first, before the tests imports

from tests.repo_layout import repo_root
from tests.support.gitrepo import git

ROOT = repo_root(__file__)
PIPELINE_JSON = ROOT / "pipeline.json"
INTERNAL_PATHS_KEY = "public_internal_paths"


def stale_prefixes(prefixes, tracked, ignored):
    """Return the prefixes that match no tracked path and are not in ignored, in input order."""
    return [p for p in prefixes if p not in ignored and not any(path.startswith(p) for path in tracked)]


def _tracked_paths() -> list[str]:
    return git(ROOT, "ls-files").splitlines()


def _ignored_prefixes(prefixes) -> set[str]:
    """Return the prefixes that git says are ignored (check-ignore exit 0); exit 1 means not ignored."""
    ignored = set()
    for prefix in prefixes:
        done = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", prefix], check=False)
        if done.returncode == 0:
            ignored.add(prefix)
    return ignored


class PipelineJsonPathsTest(unittest.TestCase):
    def test_every_internal_path_prefix_matches_a_tracked_file(self):
        prefixes = json.loads(PIPELINE_JSON.read_text(encoding="utf-8"))[INTERNAL_PATHS_KEY]
        stale = stale_prefixes(prefixes, _tracked_paths(), _ignored_prefixes(prefixes))
        self.assertEqual(stale, [], f"{INTERNAL_PATHS_KEY} holds stale prefixes (match no tracked file, not ignored): {stale}")

    def test_rule_flags_a_stale_prefix(self):
        tracked = ["docs/guide.md", "src/app.py"]
        self.assertEqual(stale_prefixes(["docs/inventory/part-"], tracked, set()), ["docs/inventory/part-"])

    def test_rule_keeps_a_matching_and_an_ignored_prefix(self):
        tracked = ["docs/guide.md"]
        self.assertEqual(stale_prefixes(["docs/", ".notes/"], tracked, {".notes/"}), [])
