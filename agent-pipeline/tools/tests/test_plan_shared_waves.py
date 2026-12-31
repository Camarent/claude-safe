"""shared: warning counts the tasks with no depends path between them: tasks ordered by depends never run side by side, so they do not share."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_publish

DOC = "src/table.json"


def ids(*nums):
    """Task ids of the given numbers, joined as the warning lists them: task-1, task-2."""
    return ", ".join(f"task-{n}" for n in nums)


class SharedWavesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def stage(self, depends, path=DOC):
        """depends: the depends ids of each task (task-1, task-2, ...), as task numbers; every task lists PATH. -> the ents list."""
        ents = []
        for i, dep in enumerate(depends, start=1):
            with open(os.path.join(self.d, f"task-{i}.md"), "w", encoding="utf-8") as f:
                f.write(f"# T{i}\nPredicted paths: {path}, src/f{i}.py\n")
            ents.append({"id": f"task-{i}", "depends": [f"task-{n}" for n in dep]})
        return ents

    def test_three_tasks_in_a_depends_chain_give_no_warning(self):
        self.assertEqual(plan_check_publish.shared_warnings(self.d, self.stage([[], [1], [2]])), [])

    def test_two_unordered_tasks_give_one_warning(self):
        got = plan_check_publish.shared_warnings(self.d, self.stage([[], []]))
        self.assertEqual(len(got), 1)
        want = f"shared: {DOC} is listed by {ids(1, 2)} (2 tasks with no depends path between them)"
        self.assertIn(want, got[0])
        self.assertEqual(plan_check.errors_of(got), [])

    def test_only_the_unordered_tasks_warn(self):
        got = plan_check_publish.shared_warnings(self.d, self.stage([[], [1], [1]]))
        self.assertEqual(len(got), 1)
        want = f"shared: {DOC} is listed by {ids(2, 3)} (2 tasks with no depends path between them)"
        self.assertIn(want, got[0])

    def test_registry_file_in_two_unordered_tasks_gives_one_warning(self):
        path = "src/edited-ids.js"
        got = plan_check_publish.shared_warnings(self.d, self.stage([[], []], path=path))
        self.assertEqual(len(got), 1)
        want = f"shared: {path} is listed by {ids(1, 2)} (2 tasks with no depends path between them)"
        self.assertIn(want, got[0])

    def test_three_unordered_tasks_give_one_warning(self):
        got = plan_check_publish.shared_warnings(self.d, self.stage([[], [], []]))
        self.assertEqual(len(got), 1)
        self.assertIn("(3 tasks with no depends path between them)", got[0])


if __name__ == "__main__":
    unittest.main()
