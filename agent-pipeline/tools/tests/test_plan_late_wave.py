"""Late-wave check (`late-wave:` error): a task in a later wave than its depends and Predicted-path overlaps need (synthetic data only)."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check
from pipeline.configuration import ORCH_LOG, WORK_DIR
from pipeline.plan_late_wave import LATE_WAVE_PREFIX, earliest_waves, late_wave_problems


class LateWaveTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-late-wave-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, wave, depends=()):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n")
        return {"id": f"task-{n}", "wave": wave, "depends": [f"task-{x}" for x in depends]}

    def test_task_placed_after_its_need_is_one_error(self):
        # b sits in wave 2 because its path overlaps a (wave 1): its wave is needed, so only c is late
        ents = [
            self.task("a", "src/a.py", 1),
            self.task("b", "src/a.py", 2),
            self.task("c", "src/c.py", 3, depends=["a"]),
        ]
        got = late_wave_problems(self.d, ents)
        self.assertEqual(got, [f"{LATE_WAVE_PREFIX}task-c is in wave 3; its depends and Predicted-path overlaps allow wave 2"])
        self.assertEqual(plan_check.errors_of(got), got, "a late-wave line fails the check")

    def test_overlap_that_holds_the_wave_is_no_error(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/a.py", 2)]
        self.assertEqual(late_wave_problems(self.d, ents), [])

    def test_overlap_chain_holds_a_later_wave(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/a.py", 2), self.task(3, "src/a.py", 3)]
        self.assertEqual(late_wave_problems(self.d, ents), [])

    def test_tight_graph_is_no_error(self):
        ents = [
            self.task(1, "src/a.py", 1),
            self.task(2, "src/b.py", 2, depends=[1]),
            self.task(3, "src/c.py", 3, depends=[2]),
        ]
        self.assertEqual(late_wave_problems(self.d, ents), [])

    def log_started(self, *tasks):
        with open(os.path.join(self.d, ORCH_LOG), "w", encoding="utf-8") as f:
            f.writelines(json.dumps({"ev": "dispatch", "task": t, "id": f"a-{t}"}) + "\n" for t in tasks)

    def test_not_started_task_skips_a_started_floor_wave(self):
        # task-1 started in wave 1: task-2 (no depends, idle wave 3) has floor wave 1, a started wave, so its earliest wave is 2
        self.log_started("task-1")
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 3)]
        self.assertEqual(earliest_waves(self.d, ents), {"task-1": 1, "task-2": 2})
        self.assertEqual(late_wave_problems(self.d, ents), [f"{LATE_WAVE_PREFIX}task-2 is in wave 3; its depends and Predicted-path overlaps allow wave 2"])

    def test_started_task_keeps_its_floor_wave(self):
        # task-1 already sits in the started wave 1: its own floor is kept, no skip
        self.log_started("task-1")
        ents = [self.task(1, "src/a.py", 1)]
        self.assertEqual(earliest_waves(self.d, ents), {"task-1": 1})
