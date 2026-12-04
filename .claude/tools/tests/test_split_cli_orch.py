"""Characterization of the cli_orch.py split: every name cli_orch.py defined before the split stays importable from pipeline.cli_orch,
and the moved retry-check group (_checks_green, _job_has_commits, _blocked_dev_is_green, _reset_fix_chain, _lint_retry_note,
_checks_for_verify, _verify_or_green, _retry_prepare: the block from _checks_green to _retry_prepare) keeps its behaviour on small
fixtures and lives in pipeline/cli_orch_cmds.py; both files stay under 500 lines."""

import argparse
import importlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch

PIPELINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
LINE_LIMIT = 500

# names cli_orch.py defined (defs, consts) before the split, pinned as they were
HEAD_DEFINED = [
    "cmd_retro",
    "warm_index",
    "_record_dispatch",
    "_dispatch_action",
    "_retro_suffix",
    "_retro_step",
    "_log_ask",
    "cmd_next",
    "cmd_leads",
    "cmd_chain",
    "_materialize_audit",
    "_VERDICT_LINE",
    "_worktree_report",
    "_fill_report_file",
    "_OVERRIDE_VERDICT",
    "_override_verdict",
    "cmd_report",
    "_checks_green",
    "_job_has_commits",
    "_blocked_dev_is_green",
    "_reset_fix_chain",
    "_lint_retry_note",
    "_checks_for_verify",
    "_verify_or_green",
    "_retry_prepare",
    "cmd_reset",
    "_refuse_in_job_worktree",
    "main",
    # imported names that tests read through pipeline.cli_orch
    "_remit_verdict",
    "_auto_retry",
    "append_event",
    "why_from",
]

# the moved group: defined in pipeline.cli_orch_cmds, re-exported by pipeline.cli_orch as the same objects
MOVED_GROUP = [
    "_checks_green",
    "_job_has_commits",
    "_blocked_dev_is_green",
    "_reset_fix_chain",
    "_lint_retry_note",
    "_checks_for_verify",
    "_verify_or_green",
    "_retry_prepare",
]


def _events(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class CliOrchSplitNames(unittest.TestCase):
    def test_every_head_name_importable_from_cli_orch(self):
        missing = [n for n in HEAD_DEFINED if not hasattr(cli_orch, n)]
        self.assertEqual(missing, [])

    def test_moved_group_is_the_same_object_in_cli_orch_cmds(self):
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        for name in MOVED_GROUP:
            with self.subTest(name=name):
                self.assertIs(getattr(cli_orch, name), getattr(cmds, name))


class CliOrchMovedGroupBehaviour(unittest.TestCase):
    def test_reset_fix_chain_writes_the_merge_ladder_for_a_merge_step(self):
        """Pin 1: retry of merge-w2 writes one retry event per ladder step (fix-gate, fix-gate-2, merge-g1, merge-g2) to the log."""
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "orch.jsonl")
            cmds._reset_fix_chain(log, argparse.Namespace(step="merge-w2"))
            tasks = [e["task"] for e in _events(log)]
        self.assertEqual(tasks, ["fix-gate-w2", "fix-gate-w2-2", "merge-w2-g1", "merge-w2-g2"])

    def test_job_has_commits_false_without_a_live_job(self):
        """Pin 2: no live job worktree for the step -> no commits to verify."""
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        with mock.patch.object(cmds.worktree, "live_job", return_value=None):
            self.assertFalse(cmds._job_has_commits(argparse.Namespace(dir=".", stage="s", step="task-1")))

    def test_checks_for_verify_skips_checks_without_commits(self):
        """Pin 3: a job with no commits -> _checks_for_verify returns None and runs no gate."""
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        with mock.patch.object(cmds, "_job_has_commits", return_value=False), mock.patch.object(cmds, "_checks_green") as green:
            self.assertIsNone(cmds._checks_for_verify(argparse.Namespace(dir=".", stage="s", step="task-1")))
        green.assert_not_called()


class CliOrchSplitSize(unittest.TestCase):
    def test_cli_orch_and_cmds_under_limit(self):
        for name in ("cli_orch.py", "cli_orch_cmds.py"):
            with self.subTest(name=name), open(os.path.join(PIPELINE, name), encoding="utf-8") as f:
                lines = sum(1 for _ in f)
            self.assertLess(lines, LINE_LIMIT, name)


if __name__ == "__main__":
    unittest.main()
