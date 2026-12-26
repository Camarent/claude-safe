"""shared: warning counts the tasks of one wave only: tasks of different waves never run together, so they do not share."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_publish

DOC = "docs/guide.md"


def ids(*nums):
    """Task ids of the given numbers, joined as the warning lists them: task-1, task-2."""
    return ", ".join(f"task-{n}" for n in nums)


class SharedWavesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def stage(self, waves, path=DOC):
        """waves: one wave number per task (task-1, task-2, ...); every task lists PATH. -> the ents list."""
        ents = []
        for i, wave in enumerate(waves, start=1):
            with open(os.path.join(self.d, f"task-{i}.md"), "w", encoding="utf-8") as f:
                f.write(f"# T{i}\nPredicted paths: {path}, src/f{i}.py\n")
            ents.append({"id": f"task-{i}", "wave": wave})
        return ents

    def test_three_tasks_in_three_waves_give_no_warning(self):
        self.assertEqual(plan_check_publish.shared_warnings(self.d, self.stage([1, 2, 3])), [])

    def test_two_tasks_in_one_wave_give_one_warning(self):
        got = plan_check_publish.shared_warnings(self.d, self.stage([1, 1]))
        self.assertEqual(len(got), 1)
        want = f"shared: {DOC} is listed by {ids(1, 2)} (2 tasks in wave 1)"
        self.assertIn(want, got[0])
        self.assertEqual(plan_check.errors_of(got), [])

    def test_only_the_wave_holding_two_warns(self):
        got = plan_check_publish.shared_warnings(self.d, self.stage([1, 1, 2]))
        self.assertEqual(len(got), 1)
        want = f"shared: {DOC} is listed by {ids(1, 2)} (2 tasks in wave 1)"
        self.assertIn(want, got[0])

    def test_registry_file_in_two_tasks_of_one_wave_gives_one_warning(self):
        path = "src/edited-ids.js"
        got = plan_check_publish.shared_warnings(self.d, self.stage([1, 1], path=path))
        self.assertEqual(len(got), 1)
        want = f"shared: {path} is listed by {ids(1, 2)} (2 tasks in wave 1)"
        self.assertIn(want, got[0])

    def test_three_tasks_in_one_wave_give_one_warning(self):
        got = plan_check_publish.shared_warnings(self.d, self.stage([2, 2, 2]))
        self.assertEqual(len(got), 1)
        self.assertIn("(3 tasks in wave 2)", got[0])


if __name__ == "__main__":
    unittest.main()
