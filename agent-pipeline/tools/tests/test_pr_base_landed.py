"""pr_base.landed: the release check falls back to the remote-tracking release ref when no local one exists."""

import os
import pathlib
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base
from tests.support.tmpdirs import tracked_mkdtemp

GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=GIT_ENV)


class LandedRemoteReleaseRefTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        _git(self.repo, "init", "-q", "-b", "trunk")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")
        # the release branch exists only as the remote-tracking ref origin/main
        _git(self.repo, "update-ref", "refs/remotes/origin/main", "trunk")
        _git(self.repo, "branch", "stage/x", "trunk")

    def test_stage_branch_adding_nothing_is_landed_via_remote_ref(self):
        self.assertEqual(pr_base.landed(self.repo, "main", "stage/x", False), "")

    def test_stage_branch_with_work_is_not_landed_via_remote_ref(self):
        _git(self.repo, "checkout", "-q", "stage/x")
        pathlib.Path(self.repo, "work.txt").write_text("work\n", encoding="utf-8")
        _git(self.repo, "add", "work.txt")
        _git(self.repo, "commit", "-q", "-m", "work")
        self.assertNotEqual(pr_base.landed(self.repo, "main", "stage/x", False), "")


if __name__ == "__main__":
    unittest.main()
