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


class DeleteTestTest(unittest.TestCase):
    """`delete-test:`: a task deletes a test file that the Test line of another task still runs."""

    def problems(self, goal, test_line, depends=("task-1",), done="C1: gone"):
        d = tracked_mkdtemp()
        Path(d, "task-1.md").write_text(f"# T1\nPredicted paths: {TEST}\nGoal: fix the caller.\nTest: {test_line}\nDone: C1: works\n", encoding="utf-8")
        Path(d, "task-2.md").write_text(f"# T2\nPredicted paths: {TEST}\nGoal: {goal}\nTest: test ! -e {TEST}\nDone: {done}\n", encoding="utf-8")
        return plan_delete_users.delete_test_problems(d, [{"id": "task-1", "depends": []}, {"id": "task-2", "depends": list(depends)}])

    def test_a_module_and_its_test_deleted_together_is_an_error(self):
        probs = self.problems(f"delete {SCRIPT} and its test {TEST}", f"pytest {TEST}")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(f"delete-test: task-2 deletes or renames {TEST}, but the Test line of task-1"), probs)

    def test_an_absence_check_in_done_deletes_the_test_file(self):
        probs = self.problems("fix the caller.", f"pytest {TEST}", done=f"C1: test ! -e {TEST}")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(f"delete-test: task-2 deletes or renames {TEST}, but the Test line of task-1"), probs)

    def test_a_test_line_naming_a_file_another_task_deletes_is_an_error(self):
        name = os.path.basename(TEST)
        for goal in (
            f"delete `{TEST}`.",
            f"remove the old file {SCRIPT} and {TEST}",
            f"`{TEST}` is deleted",
            f"rename {TEST} to tests/test_new.py",
            f"drop {TEST}",
            f"`{TEST}` was deleted",
            f"{TEST} no longer exists",
            f"remove {TEST} from the repo",
        ):
            for line in (f"pytest {TEST}", f"scripts/dev.sh test test_a.py {name}"):
                for depends in ((), ("task-1",)):
                    with self.subTest(goal=goal, line=line, depends=depends):
                        probs = self.problems(goal, line, depends)
                        self.assertEqual(len(probs), 1)
                        self.assertTrue(probs[0].startswith(f"delete-test: task-2 deletes or renames {TEST}, but the Test line of task-1"))

    def test_an_edit_of_the_file_an_absence_check_and_another_file_are_clean(self):
        for goal, line in (
            (f"remove the stale case from {TEST}", f"pytest {TEST}"),
            (f"delete {SCRIPT} and update {TEST}", f"pytest {TEST}"),
            (f"do not delete {TEST}", f"pytest {TEST}"),
            (f"never remove {TEST}; {TEST} must not be deleted", f"pytest {TEST}"),
            (f"remove {TEST} from the slow list", f"pytest {TEST}"),
            (f"delete {TEST}", f"test ! -e {TEST} && pytest {UNRELATED}"),
            (f"delete {TEST}", f"pytest {UNRELATED}"),
        ):
            with self.subTest(goal=goal, line=line):
                self.assertEqual(self.problems(goal, line), [])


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
