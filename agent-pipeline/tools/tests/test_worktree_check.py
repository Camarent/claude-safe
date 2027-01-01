"""worktree_check.run_check: one project command in a job worktree; a red exit, a time-out and a missing program are red, with the output tail."""

import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree_check
from pipeline.configuration import (
    CHECK_TAIL_LINES,
    QRUN_PREFIX,
)


def _py(code: str) -> str:
    """-> a shell command line that runs `code` with this interpreter."""
    return f"{shlex.quote(sys.executable)} -I -c {shlex.quote(code)}"


class RunCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.worktree = tmp.name

    def test_zero_exit_passes(self):
        passed, _ = worktree_check.run_check(_py("pass"), self.worktree)
        self.assertTrue(passed)

    def test_non_zero_exit_fails(self):
        passed, _ = worktree_check.run_check(_py("import sys; sys.exit(3)"), self.worktree)
        self.assertFalse(passed)

    def test_red_output_tail_keeps_the_last_lines(self):
        code = f"for i in range({CHECK_TAIL_LINES + 10}): print('line', i)\nimport sys; sys.exit(1)"
        _, tail = worktree_check.run_check(_py(code), self.worktree)
        lines = tail.splitlines()
        self.assertEqual(len(lines), CHECK_TAIL_LINES)
        self.assertEqual(lines[-1], f"line {CHECK_TAIL_LINES + 9}")

    def test_check_runs_in_the_worktree(self):
        passed, _ = worktree_check.run_check(_py("open('ran_here', 'w').close()"), self.worktree)
        self.assertTrue(passed)
        self.assertTrue(os.path.isfile(os.path.join(self.worktree, "ran_here")))

    def test_stderr_is_in_the_tail_in_output_order(self):
        code = "import sys; print('out 1', flush=True); print('err 2', file=sys.stderr, flush=True); print('out 3', flush=True); sys.exit(1)"
        _, tail = worktree_check.run_check(_py(code), self.worktree)
        self.assertEqual(tail.splitlines(), ["out 1", "err 2", "out 3"])

    def test_qrun_prefix_is_kept_in_the_executed_argv(self):
        # the prefix must reach the shell: qrun applies test_env, its scratch TMPDIR and exit 3 from it
        cmd = f"{QRUN_PREFIX}{_py('pass')}"
        with mock.patch.object(worktree_check.subprocess, "Popen", wraps=subprocess.Popen) as popen:
            worktree_check.run_check(cmd, self.worktree)
        self.assertEqual(popen.call_args.args[0], ["sh", "-c", cmd])

    def test_timeout_is_a_red_result(self):
        with mock.patch.object(worktree_check, "GATE_TIMEOUT_S", 0.5):
            passed, tail = worktree_check.run_check(_py("import time; time.sleep(30)"), self.worktree)
        self.assertFalse(passed)
        self.assertIn("ran past 0.5 s", tail)

    def test_missing_command_is_a_red_result(self):
        passed, tail = worktree_check.run_check("/nonexistent/job-check-binary", self.worktree)
        self.assertFalse(passed)
        self.assertIn("/nonexistent/job-check-binary", tail)

    def test_shell_chain_fails_when_a_later_part_fails(self):
        # sh -c runs both parts; the second one's red exit must make the whole check red
        passed, _ = worktree_check.run_check(f"{_py('pass')} && {_py('import sys; sys.exit(2)')}", self.worktree)
        self.assertFalse(passed)


if __name__ == "__main__":
    unittest.main()
