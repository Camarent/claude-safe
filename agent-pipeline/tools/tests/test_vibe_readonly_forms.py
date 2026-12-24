"""Read-only cd and recursive-read forms of the vibe bash guard: a cd into a read dir when the whole command only reads, a leading cd that
carries the directory on, a non-cd segment after a pipe or `||` that keeps the worktree dir, and the find and egrep/fgrep words. Every write, redirect
or find action next to such a cd stays refused, and so does a cd or operand that leaves the worktree and the read dirs."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp


class ReadOnlyFormsTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.read = tracked_mkdtemp(prefix="read-")
        self.outside = tracked_mkdtemp(prefix="outside-")
        self.sub = os.path.join(self.wt, "sub")
        os.makedirs(os.path.join(self.sub, "d"))
        os.makedirs(os.path.join(self.read, "pkg"))

    def _reason(self, command):
        data = {"tool_name": "file_system.bash", "tool_input": {"command": command}}
        return vg.check(data, self.wt, self.scratch, read=self.read)

    # C1: a non-cd segment after a pipe or `||` keeps the known directory

    def test_grep_after_a_pipe_with_no_cd_is_allowed(self):
        cmd = "cat a | grep -rn x d"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_grep_after_or_with_a_leading_cd_is_allowed(self):
        cmd = f"cd {self.sub} && grep -n x f 2>/dev/null || grep -rn x d"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_grep_after_a_pipe_with_a_leading_cd_is_allowed(self):
        cmd = f"cd {self.sub} && cat a | grep -rn x d"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_decoy_non_leading_cd_keeps_the_grep_directory_unknown(self):
        cmd = "false && cd sub && x || grep -rn y .."
        self.assertIn("recursive", self._reason(cmd), cmd)

    # C2: a cd into a read dir is allowed when the whole command only reads

    def test_cd_into_a_read_dir_then_a_read_is_allowed(self):
        cmd = f"cd {self.read} && cat f"
        self.assertEqual(self._reason(cmd), "", cmd)

    # C3: a leading cd carries the read dir on to a recursive read

    def test_cd_into_a_read_dir_then_a_recursive_grep_is_allowed(self):
        cmd = f"cd {self.read} && grep -rn x ."
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_a_non_leading_cd_into_a_read_dir_gives_no_known_directory(self):
        cmd = f"cat f && cd {self.read} && grep -rn x ."
        self.assertIn("recursive", self._reason(cmd), cmd)

    # C4: find and egrep/fgrep read-only, find with an action refused

    def test_cd_into_a_read_dir_then_find_without_an_action_is_allowed(self):
        cmd = f"cd {self.read} && find . -name x"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_cd_into_a_read_dir_then_find_with_delete_is_refused(self):
        cmd = f"cd {self.read} && find . -name x -delete"
        self.assertIn("-delete", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_find_with_exec_is_refused(self):
        cmd = f"cd {self.read} && find . -name x -exec cat +"
        self.assertIn("-exec", self._reason(cmd), cmd)

    # C5: refused cases, each its own test

    def test_cd_to_the_worktree_parent_is_refused(self):
        cmd = f"cd {os.path.dirname(self.wt)} && cat f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_to_a_system_dir_then_a_read_is_refused(self):
        cmd = "cd /etc && cat hosts"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_relative_rm_is_refused(self):
        cmd = f"cd {self.read} && rm f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_an_absolute_rm_is_refused(self):
        cmd = f"cd {self.read} && rm {self.read}/f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_an_absolute_touch_is_refused(self):
        cmd = f"cd {self.read} && touch {self.read}/f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_an_absolute_sed_in_place_is_refused(self):
        cmd = f"cd {self.read} && sed -i s/a/b/ {self.read}/f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_relative_tee_is_refused(self):
        cmd = f"cd {self.read} && tee f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_relative_redirect_is_refused(self):
        cmd = f"cd {self.read} && echo x > f"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_cd_into_a_read_dir_then_an_absolute_redirect_is_refused(self):
        cmd = f"cd {self.read} && echo x > {self.read}/f"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_cd_into_a_read_dir_then_a_recursive_grep_over_an_outside_path_is_refused(self):
        cmd = f"cd {self.read} && grep -rn x {self.outside}"
        self.assertIn("recursive", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_recursive_grep_climbing_out_is_refused(self):
        cmd = f"cd {self.read} && grep -rn x ../.."
        self.assertIn("recursive", self._reason(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
