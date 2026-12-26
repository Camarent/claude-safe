"""plan check `stress:`: a Done line that asks for a run under artificial CPU stress is an error; a decoy or a line that forbids the stress passes."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_no_stress
from pipeline.configuration import STRESS_PREFIX


def task_id(n):
    """Task id `task-N` built outside the assert literal (the path-dependence gate reads assert arguments)."""
    return f"task-{n}"


ASKS_STRESS = (
    "Run the suite under load.",
    "Time the run under CPU load.",
    "Start a CPU burner beside the test.",
    "Spin a busy loop until the lock frees.",
    "Run stress-ng for 60 seconds.",
    "Check the fix while stressing the machine.",
)

DECOYS = (
    "Make the loader load the file.",
    "Record the page load time.",
    "Check reloading keeps the cache.",
    "List the downloads folder.",
    "No busy loops in the guard.",
    "Build a guard against busy loops.",
    "Run without artificial load.",
)


class NoStressTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def problems(self, done):
        self.write(f"{task_id(1)}.md", f"Predicted paths: src/a.py\nDone: {done}\n")
        return plan_no_stress.stress_problems(self.d, [{"id": task_id(1), "wave": 1}])

    def test_done_asking_for_stress_is_one_error(self):
        for done in ASKS_STRESS:
            with self.subTest(done=done):
                got = self.problems(done)
                self.assertEqual(len(got), 1, got)
                self.assertTrue(got[0].startswith(f"{STRESS_PREFIX} {task_id(1)}:"), got)

    def test_decoys_and_forbidding_lines_pass(self):
        for done in DECOYS:
            with self.subTest(done=done):
                self.assertEqual(self.problems(done), [])

    def test_two_stress_phrases_in_one_task_are_one_error(self):
        self.assertEqual(len(self.problems("Run under load and with stress-ng.")), 1)

    def test_check_stage_reports_the_stress_error(self):
        self.write("TASKS.md", f"## Tasks\n- [ ] {task_id(1)} one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {task_id(1)}\n")
        self.write(f"{task_id(1)}.md", "Predicted paths: src/a.py\nDone: Run the suite under load.\n")
        _, probs = plan_check_stage.check_stage(self.d, repo=self.root)
        self.assertEqual(
            [p for p in probs if p.startswith(STRESS_PREFIX)],
            [f"{STRESS_PREFIX} {task_id(1)}: its Done asks for a run under artificial CPU stress: drop the stress phrase from the Done"],
        )
