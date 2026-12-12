"""pipeline.driver_reexec: a real git repo with two commits drives reexec_after_merge. A commit under the tools dir re-execs once with the HEAD sha as marker; a decoy commit outside it does not; a symlinked repo path still matches the tools dir."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import driver_reexec
from pipeline.configuration import REEXEC_ENV

GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def git(repo, *args):
    """Run git in REPO, fail the test on error, return stdout."""
    r = subprocess.run(["git", "-C", repo, *GIT_ID, *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def write(repo, rel, text):
    """Create or overwrite REL under REPO with TEXT, making parent dirs."""
    full = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text)


class ReexecRealGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(self.tmp, "repo")
        self.tools = os.path.join(self.repo, "tools")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        write(self.repo, "tools/a.py", "A = 1\n")
        write(self.repo, "other/x.txt", "x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "first")
        patcher = mock.patch.object(driver_reexec, "TOOLS_DIR", self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []

    def fake_exec(self, argv, environ):
        self.calls.append((list(argv), dict(environ)))

    def commit(self, rel, text, msg):
        write(self.repo, rel, text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)

    def reexec(self, repo):
        env: dict[str, str] = {}
        result = driver_reexec.reexec_after_merge(repo, environ=env, execute=self.fake_exec, argv=["driver.py"])
        return result, env

    def test_tools_commit_reexecs_once_with_head_marker(self):
        self.commit("tools/b.py", "B = 2\n", "touch tools")
        head = git(self.repo, "rev-parse", "HEAD")
        result, env = self.reexec(self.repo)
        self.assertTrue(result)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(env[REEXEC_ENV], head)
        self.assertEqual(self.calls[0][0], ["driver.py"])

    def test_decoy_commit_outside_tools_does_not_reexec(self):
        self.commit("other/x.txt", "y\n", "touch other")
        result, env = self.reexec(self.repo)
        self.assertFalse(result)
        self.assertEqual(self.calls, [])
        self.assertNotIn(REEXEC_ENV, env)

    def test_tools_in_other_repo_does_not_reexec(self):
        other_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(other_tmp.cleanup)
        other = os.path.join(other_tmp.name, "other-project")
        os.makedirs(other)
        git(other, "init", "-q")
        write(other, "tools/a.py", "A = 1\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "first in other project")
        write(other, "tools/b.py", "B = 2\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "tools-named file in other project")
        result, env = self.reexec(other)
        self.assertFalse(result)
        self.assertEqual(self.calls, [])
        self.assertNotIn(REEXEC_ENV, env)

    def test_symlinked_repo_path_still_matches_tools_dir(self):
        self.commit("tools/b.py", "B = 2\n", "touch tools")
        head = git(self.repo, "rev-parse", "HEAD")
        link = os.path.join(self.tmp, "link")
        os.symlink(self.repo, link)
        result, env = self.reexec(link)
        self.assertTrue(result)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(env[REEXEC_ENV], head)

    def test_symlink_under_tools_pointing_outside_still_reexecs(self):
        os.symlink("../other/x.txt", os.path.join(self.repo, "tools", "link.py"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "tools symlink to outside")
        head = git(self.repo, "rev-parse", "HEAD")
        result, env = self.reexec(self.repo)
        self.assertTrue(result)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(env[REEXEC_ENV], head)


if __name__ == "__main__":
    unittest.main()
