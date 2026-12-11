"""plan_check_ops_record.check_ops_record: a docs-only task whose title or Goal is a lead's manual observation is an error that names an ops-N step; a normal docs task is clean."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_ops_record
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
DOC = "docs/ops-notes.md"


class OpsRecordTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        Path(self.repo, "docs").mkdir()
        Path(self.repo, DOC).write_text("# notes\n", encoding="utf-8")
        Path(self.repo, "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)

    def check(self, body):
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check_ops_record.check_ops_record(self.d, TID, self.repo)

    def test_lead_observation_in_docs_task_is_error(self):
        probs = self.check(f"# {TID}: record the observed retry timing\nPredicted paths: {DOC}\nGoal: write the observed retry timing into {DOC}\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("ops-N", probs[0])

    def test_observation_word_in_goal_only_is_error(self):
        probs = self.check(f"# {TID}: note the retry timing\nPredicted paths: {DOC}\nGoal: write what the lead ran by hand last night\n")
        self.assertEqual(len(probs), 1)

    def test_normal_docs_task_is_clean(self):
        probs = self.check(f"# {TID}: describe the retry flow\nPredicted paths: {DOC}\nGoal: add a section on how a retry is picked\n")
        self.assertEqual(probs, [])

    def test_observation_word_with_code_output_is_clean(self):
        probs = self.check(f"# {TID}: record the observed retry timing\nPredicted paths: {DOC}, src.py\nGoal: write the observed timing\n")
        self.assertEqual(probs, [])

    def test_untracked_docs_file_is_clean(self):
        probs = self.check(f"# {TID}: record the observed retry timing\nPredicted paths: docs/new.md\nGoal: write the observed timing\n")
        self.assertEqual(probs, [])


if __name__ == "__main__":
    unittest.main()
