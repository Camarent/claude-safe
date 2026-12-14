"""Read-only tree reads inside the worktree (ls -R DIR, find DIR -name X) are allowed; outside paths, link following, find actions and grep -R stay refused."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp


class TreeReadInsideTest(unittest.TestCase):
    """An ls -R or find whose every path is inside the worktree needs no refusal."""

    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")

    def _reason(self, command):
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch)

    def test_ls_recursive_inside_the_worktree_is_allowed(self):
        for cmd in ("ls -R docs", "ls -R .", "ls -lR docs | head -3", f"ls -R {self.wt}/docs", "ls -R -- docs"):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_ls_recursive_outside_or_following_links_is_denied(self):
        for cmd in ("ls -R /etc", "ls -R ../secret", "ls -R docs /etc", "ls -LR docs", "ls -R --dereference docs", "ls -R -- -/../../etc"):
            why = self._reason(cmd)
            self.assertIn("recursive option", why, cmd)

    def test_find_inside_the_worktree_is_allowed(self):
        for cmd in ("find docs -name '*.md'", "find . -type f", "find docs -name x | head -3", "find -name x", f"find {self.wt}/docs -type d"):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_find_outside_or_following_links_is_denied(self):
        for cmd in (
            "find /etc -name x",
            "find ../secret",
            "find docs /etc -name x",
            "find -H /etc -name x",
            "find -L docs",
            "find ~ -name x",
            "find docs -follow -name x",
        ):
            why = self._reason(cmd)
            self.assertIn("recursive option", why, cmd)

    def test_find_with_an_action_is_denied_even_inside(self):
        for cmd in (
            "find docs -name x -exec cat {} +",
            "find docs -delete",
            "find docs -fprint out.txt",
            "find docs -name x -okdir ls {} +",
            "find docs -files0-from /etc/hostname",
        ):
            why = self._reason(cmd)
            self.assertIn("runs a command or writes a file", why, cmd)

    def test_grep_recursive_literal_on_an_inside_dir_is_allowed(self):
        self.assertEqual(self._reason("grep -rn needle docs"), "")

    def test_grep_capital_r_is_still_denied_inside(self):
        self.assertIn("recursive option", self._reason("grep -R needle docs"))


if __name__ == "__main__":
    unittest.main()
