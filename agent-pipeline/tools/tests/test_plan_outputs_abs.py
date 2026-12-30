"""plan_outputs.check_abs_main_paths: a report or research task's Outputs: or Test: path must not be an absolute main-checkout path (`outputs-abs:`)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_kinds, plan_outputs

PLAN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plan.py")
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

    def work_report_task(self, out, kind="report"):
        """The planning.md form of a report task whose file is under the work folder: OUT in Outputs, Predicted paths and Test."""
        with open(os.path.join(self.d, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(f"# s\nGraph: depends\n\n## Tasks\n- {TID} count - review: task\n")
        self.task(
            f"# {TID}: count\nType: {kind}\nPredicted paths: scripts/check_calls.sh, {out}\nOutputs: {out}\nAffected tests: none\nCovers: none\n"
            f"Goal: list the callers\nPattern: a.py:1\nTest: cs-qrun -- bash scripts/check_calls.sh {out}\nDone when:\n- C1 {out} lists every caller\nturns <= 5\n"
        )
        for name, text in ((".gitignore", ".work/\n"), ("a.py", "x = 1\n")):
            with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
                f.write(text)
        r = subprocess.run([sys.executable, "-I", PLAN, "check", "--stage", "s", "--dir", self.root], capture_output=True, text=True, check=False, timeout=60)
        return r.returncode, r.stdout

    def test_report_file_in_the_work_folder_passes_plan_check_by_its_absolute_path(self):
        rc, out = self.work_report_task(os.path.join(self.d, "calls.md"))
        self.assertEqual(rc, 0, out)

    def test_other_forms_of_a_work_folder_report_still_fail(self):
        for out, kind in (
            (".work/s/calls.md", "report"),
            (os.path.join(self.d, "calls.md"), "research"),
            (os.path.join(self.d, "..", "..", "calls.md"), "report"),
        ):
            rc, text = self.work_report_task(out, kind)
            self.assertEqual(rc, 2, f"{out} {kind}: {text}")

    def test_relative_outputs_and_test_pass(self):
        self.task("Type: report\nOutputs: docs/out.md\nTest: test -s docs/out.md\n")
        self.assertEqual(plan_outputs.check_abs_main_paths(self.d, TID, self.root), [])

    def test_absolute_tool_outside_repo_in_inputs_not_flagged(self):
        outside = os.path.join(os.path.dirname(self.root), "tool.py")
        self.task(f"Type: research\nInputs: {outside}\nOutputs: docs/out.md\n")
        self.assertEqual(plan_outputs.check_abs_main_paths(self.d, TID, self.root), [])
