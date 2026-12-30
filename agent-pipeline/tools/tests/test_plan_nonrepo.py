"""plan_nonrepo.check: a code task with no repo path in Predicted paths is a `nonrepo:` error; report, research and ops tasks pass."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_nonrepo
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"  # one task id for every case; asserts use TID, not a literal
REPO_PATH = "src/app.py"


class NonrepoCheck(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def check(self, header, predicted):
        text = f"{header}Predicted paths: {', '.join(predicted)}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_nonrepo.check(self.d, TID)

    def test_code_task_with_empty_predicted_paths_is_an_error(self):
        out = self.check("", [])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(plan_nonrepo.NONREPO_PREFIX))
        self.assertIn(TID, out[0])

    def test_code_task_with_only_an_absolute_path_is_an_error(self):
        self.assertEqual(len(self.check("", ["/etc/hosts"])), 1)

    def test_code_task_with_only_a_parent_path_is_an_error(self):
        self.assertEqual(len(self.check("", ["../outside.py"])), 1)

    def test_code_task_with_a_repo_path_passes(self):
        self.assertEqual(self.check("", [REPO_PATH]), [])

    def test_code_task_with_a_repo_path_among_outside_paths_passes(self):
        self.assertEqual(self.check("", ["/etc/hosts", REPO_PATH]), [])

    def test_report_research_and_ops_tasks_with_no_paths_pass(self):
        for kind in ("report", "research", "ops"):
            with self.subTest(kind=kind):
                self.assertEqual(self.check(f"Type: {kind}\n", []), [])

    def test_code_task_whose_only_file_is_a_plan_file_tells_the_planner_to_amend(self):
        for path in (".work/feat/Plan.md", "./.work/feat/phases/02-x/TASKS.md"):
            with self.subTest(path=path):
                out = self.check("Origin: fix-plan\n", [path])
                self.assertEqual(len(out), 1)
                self.assertIn("amend the plan yourself", out[0])

    def test_code_task_with_a_repo_path_beside_a_plan_file_passes(self):
        self.assertEqual(self.check("", [".work/feat/Plan.md", REPO_PATH]), [])


if __name__ == "__main__":
    unittest.main()
