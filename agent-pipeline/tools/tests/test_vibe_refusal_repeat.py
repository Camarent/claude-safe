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


class SameRuleStopTest(unittest.TestCase):
    """The pre_llm hook ends the run at the second refusal of one rule (VIBE_SAME_REFUSAL_STOP), and at VIBE_MAX_DENIALS refusals of any rules."""

    def setUp(self):
        self.wt = tracked_mkdtemp()
        self.scratch = tracked_mkdtemp()
        self.state = tracked_mkdtemp()

    def _refuse(self, command):
        """Run the pre_tool hook on the bash COMMAND in this test's state dir; the refusal is logged."""
        data = json.dumps({"tool_name": "file_system.bash", "tool_input": {"command": command}})
        with mock.patch("sys.stdin", io.StringIO(data)), mock.patch("sys.stdout", io.StringIO()):
            vibe_confine.hook_main(["pre-tool", self.wt, self.scratch, self.state])

    def _pre_llm(self, limit=5):
        """-> the pre_llm answer with LIMIT as the total cap ('' when the run goes on)."""
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.assertEqual(vibe_confine.hook_main(["pre-llm", self.wt, self.scratch, self.state, str(limit), "blocked"]), 0)
        return out.getvalue()

    def test_one_refusal_does_not_stop(self):
        self._refuse("printf x > $OUT/a.md")
        self.assertEqual(self._pre_llm(), "")

    def test_second_refusal_of_one_rule_with_two_targets_stops(self):
        self._refuse("printf x > $OUT/a.md")
        self._refuse("printf x > $OTHER/b.md")
        self.assertIn("blocked", self._pre_llm())

    def test_second_refusal_of_one_rule_with_two_absolute_targets_stops(self):
        self._refuse("printf x > /etc/a-not-here")
        self._refuse("printf x > /etc/b-not-here")
        self.assertIn("blocked", self._pre_llm())

    def test_different_rules_stop_only_at_the_total_cap(self):
        self._refuse("git push origin HEAD")
        self._refuse("printf x > $OUT/a.md")
        self.assertEqual(self._pre_llm(limit=5), "")
        self.assertIn("blocked", self._pre_llm(limit=2))

    def test_limit_zero_never_stops(self):
        self._refuse("printf x > $OUT/a.md")
        self._refuse("printf x > $OUT/b.md")
        self.assertEqual(self._pre_llm(limit=0), "")

    def test_two_approval_notices_with_one_message_do_not_stop_early(self):
        notice = json.dumps({"notification_type": "approval_requested", "tool_name": "file_system.bash", "message": "Vibe needs an approval"})
        for n in range(2):
            with (
                mock.patch("sys.stdin", io.StringIO(json.dumps({"tool_name": "file_system.bash", "tool_input": {"command": f"find dir{n} -name x"}}))),
                mock.patch("sys.stdout", io.StringIO()),
            ):
                vibe_confine.hook_main(["pre-tool", self.wt, self.scratch, self.state])
            with mock.patch("sys.stdin", io.StringIO(notice)), mock.patch("sys.stdout", io.StringIO()):
                vibe_confine.hook_main(["notify", self.wt, self.scratch, self.state])
        self.assertEqual(self._pre_llm(limit=5), "")


if __name__ == "__main__":
    unittest.main()
