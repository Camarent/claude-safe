"""plan_delete_users.delete_split_problems: a task that deletes a file while a later-wave task still edits a test or docs file naming it is a `delete-split:` error; the same task owning both, or an unrelated later test, is clean."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_delete_users
from tests.support.tmpdirs import tracked_mkdtemp

SCRIPT = "scripts/old_tool.py"
TEST = "tests/test_old_tool_caller.py"
UNRELATED = "tests/test_unrelated.py"
EARLY_TASK = "task-1"
BACKLOG_TASK = "task-2"


class DeleteSplitTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.repo = tracked_mkdtemp()
        Path(self.repo, "tests").mkdir()
        Path(self.repo, TEST).write_text(f"from scripts import old_tool  # calls {SCRIPT}\n", encoding="utf-8")
        Path(self.repo, UNRELATED).write_text("def test_nothing():\n    pass\n", encoding="utf-8")

    def tasks(self, first_text, second_text):
        Path(self.d, f"{EARLY_TASK}.md").write_text(first_text, encoding="utf-8")
        Path(self.d, f"{BACKLOG_TASK}.md").write_text(second_text, encoding="utf-8")
        ents = [{"id": EARLY_TASK, "depends": []}, {"id": BACKLOG_TASK, "depends": [EARLY_TASK]}]
        return plan_delete_users.delete_split_problems(self.d, ents, self.repo)

    def test_wave1_deletes_script_wave2_deletes_its_test_errors(self):
        probs = self.tasks(
            f"# T1\nPredicted paths: {SCRIPT}\nGoal: delete `{SCRIPT}`.\n",
            f"# T2\nPredicted paths: {TEST}\nGoal: delete `{TEST}`.\n",
        )
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("delete-split:"))
        self.assertIn(EARLY_TASK, probs[0])
        self.assertIn(BACKLOG_TASK, probs[0])
        self.assertIn(TEST, probs[0])

    def test_same_task_owning_script_and_test_is_clean(self):
        probs = self.tasks(
            f"# T1\nPredicted paths: {SCRIPT}, {TEST}\nGoal: delete `{SCRIPT}` and `{TEST}`.\n",
            f"# T2\nPredicted paths: {TEST}, {UNRELATED}\nGoal: edit `{TEST}` and `{UNRELATED}`.\n",
        )
        self.assertEqual(probs, [])

    def test_test_edited_in_earlier_wave_than_deletion_is_clean(self):
        probs = self.tasks(
            f"# T1\nPredicted paths: {TEST}\nGoal: edit `{TEST}`.\n",
            f"# T2\nPredicted paths: {SCRIPT}\nGoal: delete `{SCRIPT}`.\n",
        )
        self.assertEqual(probs, [])

    def test_backlog_wave_task_with_unrelated_test_is_clean(self):
        probs = self.tasks(
            f"# T1\nPredicted paths: {SCRIPT}\nGoal: delete `{SCRIPT}`.\n",
            f"# T2\nPredicted paths: {UNRELATED}\nGoal: edit `{UNRELATED}`.\n",
        )
        self.assertEqual(probs, [])


if __name__ == "__main__":
    unittest.main()
