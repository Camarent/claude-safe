"""A compound line is judged per segment: only the segment that reads outside the worktree is refused, and the refusal names that segment."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp


class CompoundLineTest(unittest.TestCase):
    """A read, an echo separator and an in-worktree recursive grep pass as one line; an outside recursive segment is refused by name."""

    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")

    def _reason(self, command):
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch)

    def test_read_echo_and_inside_recursive_grep_pass_as_a_whole(self):
        for cmd in (
            "cat docs/a.md; echo ---; grep -rn needle docs",
            "echo start && grep -rn needle docs | head -3",
            "cat docs/a.md && ls -R docs && echo done",
            "true && find docs -name '*.md' | head -3",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_outside_recursive_segment_is_refused_and_named(self):
        why = self._reason("cat README.md && grep -rn needle /etc")
        self.assertIn("segment `grep -rn needle /etc` is refused", why)
        self.assertNotIn("segment `cat README.md`", why)

    def test_outside_find_segment_is_named_not_the_whole_line(self):
        why = self._reason("echo start; find /etc -name passwd")
        self.assertIn("segment `find /etc -name passwd` is refused", why)
        self.assertNotIn("echo start;", why)

    def test_echo_true_and_head_are_never_refused_alone(self):
        for cmd in ("echo needle", "true", "head -3 docs/a.md", "echo /etc && true"):
            self.assertEqual(self._reason(cmd), "", cmd)


if __name__ == "__main__":
    unittest.main()
