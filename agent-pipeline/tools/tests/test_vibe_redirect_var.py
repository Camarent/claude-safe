"""A shell redirect whose target holds a variable or command substitution is refused with the way out: the full literal path, or a script file for a loop. It does not claim the target is outside the worktree. A literal target keeps its text."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import vibe_confine
from pipeline.vibe_deny import RETRY_MARK
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp


def _bash(command):
    """-> the tool_input payload of the Vibe bash call COMMAND."""
    return {"tool_name": "file_system.bash", "tool_input": {"command": command}}


def _example(reason):
    """-> the command in the backticked span after `Example: ` in REASON."""
    return reason.partition("Example: `")[2].partition("`")[0]


class VariableRedirectTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")

    def _check(self, command, wt=None):
        """-> the reason the guard gives for the bash COMMAND ('' when allowed)."""
        return vibe_confine.check(_bash(command), wt or self.wt, self.scratch)

    def test_variable_target_is_refused_with_the_full_path_advice(self):
        reason = self._check("printf x > $OUT/file.md")
        self.assertIn("no variable", reason)
        self.assertIn("full literal path", reason)

    def test_variable_target_names_the_script_file_for_a_loop(self):
        reason = self._check("printf x > $OUT/file.md")
        self.assertIn("script file", reason)
        self.assertIn(self.scratch, reason)

    def test_variable_target_does_not_claim_it_is_outside_the_worktree(self):
        reason = self._check("printf x > $OUT/file.md")
        self.assertNotIn("outside", reason)

    def test_command_substitution_target_is_refused_the_same_way(self):
        reason = self._check("printf x > $(pwd)/file.md")
        self.assertIn("full literal path", reason)
        self.assertNotIn("outside", reason)

    def test_suggested_example_is_allowed_by_the_real_guard(self):
        reason = self._check("printf x > $OUT/file.md")
        example = _example(reason)
        self.assertTrue(example, reason)
        self.assertEqual(self._check(example), "")

    def test_refusal_keeps_the_retry_mark_for_a_repeat(self):
        reason = self._check("printf x > $OUT/file.md")
        self.assertIn(RETRY_MARK, reason)

    def test_literal_target_inside_the_worktree_is_allowed(self):
        self.assertEqual(self._check(f"printf x > {self.wt}/file.md"), "")

    def test_literal_target_outside_keeps_today_text(self):
        reason = self._check("printf x > /etc/zz-not-here")
        self.assertIn("shell redirect to /etc/zz-not-here is outside the job worktree", reason)

    def test_variable_refusal_works_in_a_repo_without_claude_safe_files(self):
        repo = tracked_mkdtemp(prefix="repo-")
        git(repo, "init", "-q")
        reason = self._check("printf x > $OUT/file.md", wt=repo)
        self.assertIn("full literal path", reason)
        self.assertNotIn("outside", reason)


if __name__ == "__main__":
    unittest.main()
