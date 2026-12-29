"""Job worktree check: the project's job_check_cmd runs in the job worktree after a dev report; a red exit is a FAIL with the output tail."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gate_record, worktree_check
from pipeline.configuration import (
    DONE,
    FAIL,
    JOB_CHECK_CMD_KEY,
    JOB_CHECK_TAIL_LINES,
    PROJECT_DEFAULTS,
    QRUN_PREFIX,
    VERDICT_PREFIX,
)
from tests.support.gate_record import make_repo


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
        code = f"for i in range({JOB_CHECK_TAIL_LINES + 10}): print('line', i)\nimport sys; sys.exit(1)"
        _, tail = worktree_check.run_check(_py(code), self.worktree)
        lines = tail.splitlines()
        self.assertEqual(len(lines), JOB_CHECK_TAIL_LINES)
        self.assertEqual(lines[-1], f"line {JOB_CHECK_TAIL_LINES + 9}")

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


class MainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = os.path.join(tmp.name, "ws")
        self.worktree = os.path.join(tmp.name, "wt")
        os.mkdir(self.workspace)
        os.mkdir(self.worktree)

    def run_main(self, job_check_cmd):
        with open(os.path.join(self.workspace, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({JOB_CHECK_CMD_KEY: job_check_cmd}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = worktree_check.main(["--dir", self.workspace, "--worktree", self.worktree])
        return code, out.getvalue().splitlines()

    def test_setting_off_is_done(self):
        code, lines = self.run_main(None)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], f"{VERDICT_PREFIX}{DONE}")

    def test_green_check_is_done(self):
        code, lines = self.run_main(_py("pass"))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], f"{VERDICT_PREFIX}{DONE}")

    def test_red_check_is_fail_with_its_output(self):
        code, lines = self.run_main(_py("print('lint: E501 in foo.py'); import sys; sys.exit(1)"))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], f"{VERDICT_PREFIX}{FAIL}")
        self.assertIn("lint: E501 in foo.py", lines[1:])

    def test_default_setting_is_off(self):
        self.assertIsNone(PROJECT_DEFAULTS[JOB_CHECK_CMD_KEY])


class JobCheckRecordReuseTest(unittest.TestCase):
    """The job check record: a green run on an unchanged tree is not rerun; a red run is never reused; the key is the sh -c argv."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = os.path.join(tmp.name, "ws")
        self.worktree = make_repo(os.path.join(tmp.name, "wt"), {"x.txt": "1"})
        os.mkdir(self.workspace)

    def run_main(self, job_check_cmd):
        with open(os.path.join(self.workspace, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({JOB_CHECK_CMD_KEY: job_check_cmd}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            worktree_check.main(["--dir", self.workspace, "--worktree", self.worktree])
        return out.getvalue().splitlines()

    def test_second_green_run_on_unchanged_tree_is_not_rerun(self):
        cmd = _py("pass")
        first = self.run_main(cmd)
        second = self.run_main(cmd)
        self.assertEqual(first[0], f"{VERDICT_PREFIX}{DONE}")
        self.assertIn("exited 0", first[1])
        self.assertEqual(second[0], f"{VERDICT_PREFIX}{DONE}")
        self.assertIn("not rerun", second[1])

    def test_red_run_is_never_reused(self):
        cmd = _py("import sys; sys.exit(1)")
        self.assertEqual(self.run_main(cmd)[0], f"{VERDICT_PREFIX}{FAIL}")
        second = self.run_main(cmd)
        self.assertEqual(second[0], f"{VERDICT_PREFIX}{FAIL}")
        self.assertNotIn("not rerun", "\n".join(second))

    def test_record_key_is_the_sh_c_argv_of_the_command(self):
        cmd = _py("pass")
        self.run_main(cmd)
        recs = gate_record.records(self.worktree)
        self.assertEqual([r["cmd"] for r in recs], [["sh", "-c", cmd]])
        self.assertIn(cmd, gate_record.passed_gates(self.worktree, [cmd]))

    def test_shell_operator_command_writes_no_record(self):
        self.run_main(f"{_py('pass')} && {_py('pass')}")
        self.assertEqual(gate_record.records(self.worktree), [])


if __name__ == "__main__":
    unittest.main()
