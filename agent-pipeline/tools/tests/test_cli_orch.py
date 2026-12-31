"""Behaviour pins on the retry-check group that cli_orch re-exports from pipeline/cli_orch_cmds.py: small fixtures, same results as before the split."""

import argparse
import importlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree_base
from pipeline.configuration import EV_DISPATCH, EV_REPORT, SCRIPT_REPEAT_MAX


def _events(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class CliOrchMovedGroupBehaviour(unittest.TestCase):
    def test_reset_fix_chain_writes_the_merge_ladder_for_a_merge_step(self):
        """Pin 1: retry of merge-b2 writes one retry event per ladder step (fix-gate, fix-gate-2, merge-g1, merge-g2) to the log."""
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "orch.jsonl")
            cmds.reset_fix_chain(log, argparse.Namespace(step="merge-b2"))
            tasks = [e["task"] for e in _events(log)]
        self.assertEqual(tasks, ["fix-gate-b2", "fix-gate-b2-2", "merge-b2-g1", "merge-b2-g2"])

    def test_job_has_commits_false_without_a_live_job(self):
        """Pin 2: no live job worktree for the step -> no commits to verify."""
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        with mock.patch.object(worktree_base, "live_job", return_value=None):
            self.assertFalse(cmds._job_has_commits(argparse.Namespace(dir=".", stage="s", step="task-1")))

    def test_checks_for_verify_skips_checks_without_commits(self):
        """Pin 3: a job with no commits -> _checks_for_verify returns None and runs no gate."""
        cmds = importlib.import_module("pipeline.cli_orch_cmds")
        with mock.patch.object(cmds, "_job_has_commits", return_value=False), mock.patch.object(cmds, "_checks_green") as green:
            self.assertIsNone(cmds._checks_for_verify(argparse.Namespace(dir=".", stage="s", step="task-1")))
        green.assert_not_called()


class DispatchActionRepeatTest(unittest.TestCase):
    def test_script_step_at_the_repeat_limit_asks_main(self):
        """Pin 4: a script step that already ran SCRIPT_REPEAT_MAX times with the same why -> _dispatch_action returns ask_main, dispatches nothing."""
        cli_orch = importlib.import_module("pipeline.cli_orch")
        why = "job check"
        evs = [{"ev": EV_REPORT, "id": "r0", "task": "task-1", "role": "dev"}]
        for i in range(SCRIPT_REPEAT_MAX):
            evs.append({"ev": EV_DISPATCH, "id": f"a{i}", "task": "task-1", "role": "script", "why": why, "answers": ""})
            evs.append({"ev": EV_REPORT, "id": f"a{i}", "task": "task-1", "role": "script"})
        step = {"agent": "script", "task": "task-1", "why": why}
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "orch.jsonl")
            out = cli_orch._dispatch_action(argparse.Namespace(stage="feat/phases/01-x"), log, evs, {"dispatches": [step]})
        self.assertEqual(out["action"], "ask_main")
        self.assertIn("task-1", out["message"])


if __name__ == "__main__":
    unittest.main()
