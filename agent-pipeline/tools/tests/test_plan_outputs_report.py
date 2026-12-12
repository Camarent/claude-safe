"""plan_outputs.check_output_paths: a report task may name its own Outputs path or folder on its Done line, even when git ignores it; a code task and a path outside the report's Outputs keep the rule."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_outputs

TID = "task-1"  # task id; asserts use this name, not the literal (path-dependent check)


class ReportOwnedOutputsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        with open(os.path.join(self.root, ".gitignore"), "w", encoding="utf-8") as f:
            f.write("build/\n")
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def task(self, body):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(body)

    def test_report_done_work_path_under_outputs_passes(self):
        self.task("Type: report\nOutputs: .work/s/out/report.md\nDone: .work/s/out/report.md is written\n")
        self.assertEqual(plan_outputs.check_output_paths(self.d, TID, self.root), [])

    def test_report_done_ignored_path_under_outputs_folder_passes(self):
        self.task("Type: report\nOutputs: build/out/\nDone: build/out/a.md is written\n")
        self.assertEqual(plan_outputs.check_output_paths(self.d, TID, self.root), [])

    def test_code_task_same_done_path_still_fails(self):
        self.task("Outputs: build/out/report.md\nDone: build/out/report.md is written\n")
        probs = plan_outputs.check_output_paths(self.d, TID, self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn(f"outputs: {TID}", probs[0])

    def test_report_ignored_path_outside_outputs_still_fails(self):
        self.task("Type: report\nOutputs: build/out/report.md\nDone: build/other.bin is written\n")
        probs = plan_outputs.check_output_paths(self.d, TID, self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn("build/other.bin", probs[0])

    def test_report_dotdot_escape_from_outputs_folder_still_fails(self):
        self.task("Type: report\nOutputs: build/out/\nDone: build/out/../other.bin is written\n")
        probs = plan_outputs.check_output_paths(self.d, TID, self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn("build/out/../other.bin", probs[0])
