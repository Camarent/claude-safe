"""plan_hook_site: a Goal, Done or Scope line that claims a check symbol is hooked in a pipeline file warns when that file never calls the symbol."""

import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_hook_site

TID = "task-1"  # task id under test
SYM = "check_widget"  # the check symbol a task claims is hooked
HOOK = "plan_hook.py"  # the pipeline file a task names as the hook site
OTHER = "plan_other.py"  # a pipeline file that calls SYM, so the finding can name it
CALLS = f"def run():\n    return {SYM}(1)\n"  # a pipeline file body that calls SYM
DEFINES = f"def {SYM}(x):\n    return x\n"  # a pipeline file that only defines SYM, no call


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = os.path.join(td.name, "pipeline")
        self.d = os.path.join(td.name, "stage")
        os.makedirs(self.root)
        os.makedirs(self.d)

    def write(self, folder, rel, text):
        path = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def task(self, *lines):
        self.write(self.d, TID + ".md", "".join(line + "\n" for line in lines))

    def check(self):
        return plan_hook_site.check_hook_site(self.d, TID, root=self.root)

    def test_false_hook_claim_warns_and_names_the_caller(self):
        self.write(self.root, HOOK, DEFINES)
        self.write(self.root, OTHER, CALLS)
        self.task(f"Done: C1 `{SYM}` is hooked in `{HOOK}` for every task.")
        got = self.check()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("hook-site: task-1:"))
        self.assertIn(f"which never calls it; pipeline files that call {SYM}: {OTHER}", got[0])

    def test_false_claim_with_no_caller_names_none(self):
        self.write(self.root, HOOK, DEFINES)
        self.task(f"Goal: `{SYM}` is wired into `{HOOK}`.")
        got = self.check()
        self.assertEqual(len(got), 1)
        self.assertIn(f"pipeline files that call {SYM}: none", got[0])

    def test_true_hook_claim_stays_silent(self):
        self.write(self.root, HOOK, CALLS)
        self.task(f"Scope: `{SYM}` is called in `{HOOK}` from the stage check.")
        self.assertEqual(self.check(), [])

    def test_non_claim_line_stays_silent(self):
        self.write(self.root, HOOK, DEFINES)
        self.task(f"Goal: `{SYM}` lives in `{HOOK}`, nothing more.")
        self.assertEqual(self.check(), [])

    def test_claim_outside_goal_done_scope_stays_silent(self):
        self.write(self.root, HOOK, DEFINES)
        self.task(f"Notes: `{SYM}` is hooked in `{HOOK}`.")
        self.assertEqual(self.check(), [])

    def test_task_without_claim_never_reads_pipeline(self):
        def boom(_root):
            raise AssertionError("pipeline texts read for a task with no claim")

        self.write(self.root, HOOK, CALLS)
        self.task(f"Goal: `{SYM}` lives in `{HOOK}`, nothing more.")
        with unittest.mock.patch.object(plan_hook_site, "_pipeline_texts", boom):
            self.assertEqual(self.check(), [])

    def test_claimed_file_missing_from_pipeline_stays_silent(self):
        self.write(self.root, OTHER, CALLS)
        self.task(f"Done: `{SYM}` is hooked in `{HOOK}`.")
        self.assertEqual(self.check(), [])


if __name__ == "__main__":
    unittest.main()
