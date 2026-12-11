"""Vibe dev calls from docs/research/retry-hardening-vibe-refusals.md: a cd into the worktree, then a recursive grep over relative operands, with a pipe after it.

The two refused calls of dispatches a249 and a266 are the fixtures. Decoys (a cd or an operand that leaves the worktree or reaches the repo root) stay refused.
"""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp


def _job():
    """-> (worktree, scratch) temp dirs for one test; both are removed when the test ends."""
    return tracked_mkdtemp(prefix="wt-"), tracked_mkdtemp(prefix="scratch-")


class DevGrepAfterCdTest(unittest.TestCase):
    """A dev greps its worktree after a `cd` into it: the search reads only worktree files, so it is allowed."""

    def setUp(self):
        self.wt, self.scratch = _job()
        self.project_x = os.path.join(self.wt, "project-x")
        os.makedirs(os.path.join(self.project_x, "worker"))
        os.makedirs(os.path.join(self.project_x, "core"))

    def _reason(self, command):
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch)

    def test_a249_symbol_search_in_the_worktree_is_allowed(self):
        cmd = f'cd {self.project_x} && grep -rn "KATA_TARGETS\\|build_router\\|\\[targets\\]" worker/ --include=* | head -20'
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_a266_error_search_in_the_worktree_is_allowed(self):
        cmd = f'cd {self.project_x} && grep -rn "model_error" core/ worker/ 2>/dev/null | grep -v ".venv" | head -20'
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_decoy_cd_to_the_repo_root_is_refused(self):
        repo_root = os.path.dirname(self.wt)
        cmd = f'cd {repo_root} && grep -rn "model_error" core/ worker/ | head -20'
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_decoy_recursive_operand_outside_the_worktree_is_refused(self):
        outside = tracked_mkdtemp(prefix="outside-")
        cmd = f'cd {self.project_x} && grep -rn "model_error" {outside} | head -20'
        self.assertIn("recursive", self._reason(cmd), cmd)

    def test_decoy_relative_operand_climbing_out_is_refused(self):
        cmd = f'cd {self.project_x} && grep -rn "model_error" ../../.. | head -20'
        self.assertIn("recursive", self._reason(cmd), cmd)

    def test_decoy_cd_out_then_recursive_grep_is_refused(self):
        cmd = 'cd /etc && grep -rn "model_error" core/ | head -20'
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_decoy_cd_in_a_pipe_makes_the_grep_directory_unknown(self):
        cmd = f'cd {self.project_x} | cat && grep -rn "model_error" core/'
        self.assertIn("recursive", self._reason(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
