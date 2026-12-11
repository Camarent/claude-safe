"""A refused git or env call that comes back the same way gets the short deny text: the refusal and the allowed form, no example."""

import io
import json
import os
import sys
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import vibe_confine
from pipeline.vibe_deny import RETRY_MARK
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp


class RepeatedRefusalTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp()
        self.scratch = tracked_mkdtemp()
        self.state = tracked_mkdtemp()

    def _deny(self, command, wt=None):
        """-> the deny reason the pre-tool hook gives for the bash call COMMAND, run in the state dir of this test."""
        data = json.dumps({"tool_name": "file_system.bash", "tool_input": {"command": command}})
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(data)), mock.patch("sys.stdout", out):
            self.assertEqual(vibe_confine.hook_main(["pre-tool", wt or self.wt, self.scratch, self.state]), 0)
        return json.loads(out.getvalue())["reason"]

    def _first_then_repeat(self, command, wt=None):
        """-> (first, repeat): the deny reasons of two calls of the same refused COMMAND."""
        return self._deny(command, wt), self._deny(command, wt)

    def test_repeated_git_push_refusal_drops_the_example(self):
        first, repeat = self._first_then_repeat("git push origin HEAD")
        self.assertIn(RETRY_MARK, first)
        self.assertNotIn("Example:", repeat)
        self.assertEqual(repeat, first.partition(RETRY_MARK)[0].rstrip())

    def test_repeated_git_commit_refusal_drops_the_example(self):
        first, repeat = self._first_then_repeat("git commit -m x")
        self.assertIn(RETRY_MARK, first)
        self.assertEqual(repeat, first.partition(RETRY_MARK)[0].rstrip())

    def test_repeated_git_alias_refusal_drops_the_example(self):
        first, repeat = self._first_then_repeat("git -c alias.p=push status")
        self.assertIn(RETRY_MARK, first)
        self.assertEqual(repeat, first.partition(RETRY_MARK)[0].rstrip())

    def test_repeated_git_env_config_refusal_drops_the_example(self):
        first, repeat = self._first_then_repeat("GIT_CONFIG_COUNT=1 git status")
        self.assertIn(RETRY_MARK, first)
        self.assertEqual(repeat, first.partition(RETRY_MARK)[0].rstrip())

    def test_a_repo_without_claude_safe_files_gets_the_same_short_repeat(self):
        repo = tracked_mkdtemp()
        git(repo, "init", "-q")
        first, repeat = self._first_then_repeat("git push origin HEAD", wt=repo)
        self.assertIn(RETRY_MARK, first)
        self.assertNotIn("Example:", repeat)
        self.assertTrue(os.path.isdir(os.path.join(repo, ".git")))


if __name__ == "__main__":
    unittest.main()
