"""plan_check: an Outputs: or Predicted paths: entry that resolves outside the job worktree is an error (worktree: prefix, path and reason in the message); a path inside the worktree passes."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_outputs
from pipeline.configuration.planning import WORKTREE_PATH_PREFIX

TID = "task-1"  # task id; asserts use this name, not the literal


class OutputsInWorktreeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "wt", "claude-safe")
        os.makedirs(os.path.join(self.repo, "src"))
        self.d = os.path.join(self.repo, ".work", "s")
        os.makedirs(self.d)
        # the main checkout's scratch folder: outside this job worktree
        self.outside = os.path.join(self.root, "main", ".work", "s", "stage-report.md")

    def task(self, body):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(body)

    def test_absolute_path_outside_worktree_in_predicted_paths_fails(self):
        self.task(f"Predicted paths: {self.outside}\n")
        probs = plan_outputs.check_worktree_paths(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(f"{WORKTREE_PATH_PREFIX} {TID}: path `{self.outside}`"))
        self.assertIn("outside the job worktree", probs[0])
        self.assertIn("a task writes only inside its worktree", probs[0])

    def test_absolute_path_outside_worktree_in_outputs_fails(self):
        self.task(f"Predicted paths: src/a.py\nOutputs: {self.outside}\n")
        probs = plan_outputs.check_worktree_paths(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertIn(f"path `{self.outside}`", probs[0])

    def test_relative_path_climbing_out_of_worktree_fails(self):
        self.task("Predicted paths: ../../main/x.md\n")
        probs = plan_outputs.check_worktree_paths(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertIn("path `../../main/x.md`", probs[0])

    def test_path_inside_worktree_passes(self):
        self.task(f"Predicted paths: src/a.py, {os.path.join(self.repo, 'src', 'b.py')}\nOutputs: src/a.py\n")
        self.assertEqual(plan_outputs.check_worktree_paths(self.d, TID, self.repo), [])
