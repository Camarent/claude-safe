"""plan_outputs.check_abs_main_paths: a report or research task's Outputs: or Test: path must not be an absolute main-checkout path (`outputs-abs:`)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_kinds, plan_outputs

TID = "task-1"  # task id; asserts use this name, not the literal (path-dependent check)


class AbsMainPathsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        self.abs_out = os.path.join(self.root, "docs", "out.md")

    def task(self, body):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(body)

    def test_absolute_outputs_under_repo_fails_report(self):
        self.task(f"Type: report\nOutputs: {self.abs_out}\n")
        probs = plan_outputs.check_abs_main_paths(self.d, TID, self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn(f"outputs-abs: {TID}: path `{self.abs_out}` is an absolute main-checkout path", probs[0])
        self.assertIn("must be relative to the worktree", probs[0])

    def test_absolute_test_path_under_repo_fails_research(self):
        self.task(f"Type: research\nTest: test -s {self.abs_out}\n")
        probs = plan_outputs.check_abs_main_paths(self.d, TID, self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn(f"outputs-abs: {TID}: path `{self.abs_out}`", probs[0])

    def test_absolute_outputs_reach_check_kinds_for_report(self):
        self.task(f"Type: report\nOutputs: {self.abs_out}\n")
        entry = {"id": TID, "depends": []}
        probs = plan_kinds.check_kinds(self.d, entry, [entry], self.root)
        self.assertTrue(any(p.startswith(f"outputs-abs: {TID}:") for p in probs), probs)

    def test_relative_outputs_and_test_pass(self):
        self.task("Type: report\nOutputs: docs/out.md\nTest: test -s docs/out.md\n")
        self.assertEqual(plan_outputs.check_abs_main_paths(self.d, TID, self.root), [])

    def test_absolute_tool_outside_repo_in_inputs_not_flagged(self):
        outside = os.path.join(os.path.dirname(self.root), "tool.py")
        self.task(f"Type: research\nInputs: {outside}\nOutputs: docs/out.md\n")
        self.assertEqual(plan_outputs.check_abs_main_paths(self.d, TID, self.root), [])
