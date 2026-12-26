"""orch retry prints one stderr line naming the dispatches it queued: the retried step and its fix-chain, or nothing when the merged branch queues no dev."""

import argparse
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import (
    cli_orch,
    cli_orch_cmds,  # sys.path set on the line above, before the pipeline import
    worktree_marks,
    worktree_merge,
)
from pipeline.util import read_jsonl  # sys.path set on the line above, before the pipeline import


class RetryDispatchLine(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = t.name
        os.makedirs(f"{self.t}/.work/s")
        p = mock.patch.object(cli_orch_cmds, "retry_prepare", return_value=(False, []))
        p.start()
        self.addCleanup(p.stop)

    def retry(self, step, merged=False):
        """Run cmd_reset retry of STEP; -> the stderr text it printed."""
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step=step, note="", from_step="")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            if merged:
                with mock.patch.object(worktree_marks, "is_merged", return_value=True), mock.patch.object(worktree_merge, "empty_job", return_value=False):
                    cli_orch.cmd_reset(a)
            else:
                cli_orch.cmd_reset(a)
        return err.getvalue()

    def test_plain_retry_names_the_step(self):
        self.assertEqual(self.retry("task-1"), "retry task-1: queued dispatches: task-1\n")

    def test_merge_retry_names_the_step_and_its_fix_chain(self):
        self.assertEqual(
            self.retry("merge-w2"),
            "retry merge-w2: queued dispatches: merge-w2, fix-gate-w2, fix-gate-w2-2, merge-w2-g1, merge-w2-g2\n",
        )
        retried = [e["task"] for e in read_jsonl(f"{self.t}/.work/s/orch.jsonl") if e["ev"] == "retry"]
        self.assertEqual(retried, ["fix-gate-w2", "fix-gate-w2-2", "merge-w2-g1", "merge-w2-g2", "merge-w2"])

    def test_merged_branch_retry_prints_nothing(self):
        self.assertEqual(self.retry("task-1", merged=True), "")

    def test_timed_out_merge_check_still_names_the_step(self):
        with (
            mock.patch.object(worktree_marks, "is_merged", return_value=True),
            mock.patch.object(worktree_merge, "empty_job", side_effect=subprocess.TimeoutExpired(cmd="git", timeout=1)),
        ):
            self.assertEqual(self.retry("task-1"), "retry task-1: queued dispatches: task-1\n")


if __name__ == "__main__":
    unittest.main()
