"""A quoted redirect word in ls or find keeps the path operand after it checked: shlex drops the quotes, so `'>'` reads as a bare `>`, and the word after a bare `>` is a path, not a redirect target. A word that carries its own target (`2>/dev/null`) is still dropped."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import vibe_confine
from pipeline.vibe_deny import RETRY_MARK
from tests.support.tmpdirs import tracked_mkdtemp


def _bash(command):
    """-> the tool_input payload of the Vibe bash call COMMAND."""
    return {"tool_name": "file_system.bash", "tool_input": {"command": command}}


class QuotedRedirectOperandTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.outside = tracked_mkdtemp(prefix="outside-")

    def _check(self, command):
        """-> the reason the guard gives for the bash COMMAND ('' when allowed)."""
        return vibe_confine.check(_bash(command), self.wt, self.scratch)

    def test_ls_quoted_bare_redirect_keeps_outside_operand_refused(self):
        reason = self._check(f"ls -R '>' {self.outside}")
        self.assertTrue(reason)
        self.assertIn(RETRY_MARK, reason)

    def test_ls_quoted_stderr_redirect_keeps_outside_operand_refused(self):
        self.assertTrue(self._check(f"ls -R '2>' {self.outside}"))

    def test_ls_quoted_input_redirect_keeps_outside_operand_refused(self):
        self.assertTrue(self._check(f"ls -R '<' {self.outside}"))

    def test_find_quoted_bare_redirect_keeps_outside_operand_refused(self):
        self.assertTrue(self._check(f"find '>' {self.outside} -name passwd"))

    def test_find_quoted_stderr_redirect_keeps_outside_operand_refused(self):
        self.assertTrue(self._check(f"find '2>' {self.outside} -name passwd"))

    def test_ls_quoted_bare_redirect_with_worktree_operand_stays_allowed(self):
        self.assertEqual(self._check("ls -R '>' ."), "")

    def test_ls_hash_in_word_keeps_quoted_bare_redirect_operand_refused(self):
        self.assertTrue(self._check(f"ls -R x#y '>' {self.outside}"))

    def test_find_hash_in_word_keeps_quoted_bare_redirect_operand_refused(self):
        self.assertTrue(self._check(f"find x#y '>' {self.outside} -name passwd"))

    def test_ls_hash_in_word_with_worktree_operand_stays_allowed(self):
        self.assertEqual(self._check("ls -R x#y '>' ."), "")

    def test_ls_quoted_hash_with_outside_operand_stays_refused(self):
        self.assertTrue(self._check(f"ls -R '#' '>' {self.outside}"))

    def test_unquoted_stderr_redirect_keeps_its_verdict(self):
        self.assertEqual(self._check("ls -R . 2>/dev/null"), "")


if __name__ == "__main__":
    unittest.main()
