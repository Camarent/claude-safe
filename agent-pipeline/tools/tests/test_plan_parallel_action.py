"""Actionable parallel hints end to end on a synthetic stage: one hint per movable pair, a remaining-count gap line, no shared Predicted path within one wave (synthetic data only)."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_publish
from pipeline.configuration import PARALLEL_HINT_GAP_KEY, WORK_DIR
from pipeline.plan_late_wave import late_wave_problems
from pipeline.plan_parallel import PARALLEL_WARN_PREFIX, parallel_candidates


class ParallelActionTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-parallel-action-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, wave, depends=()):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n")
        return {"id": f"task-{n}", "wave": wave, "depends": [f"task-{x}" for x in depends]}

    def set_settings(self, settings):
        with open(os.path.join(self.root, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump(settings, f)

    # C1: a movable late task gives one actionable hint; a chain-pinned one gives none
    def test_movable_pair_in_waves_one_and_three_gives_one_hint(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 3)]
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(PARALLEL_WARN_PREFIX))
        self.assertIn("1 task pair(s)", got[0])

    def test_late_task_pinned_by_depends_chain_gives_no_hint(self):
        ents = [
            self.task(1, "src/a.py", 1),
            self.task(2, "src/b.py", 2, depends=[1]),
            self.task(3, "src/c.py", 3, depends=[2]),
            self.task(4, "src/d.py", 1),
        ]
        self.assertEqual(parallel_candidates(self.d, ents), [])
        self.assertEqual(late_wave_problems(self.d, ents), [])

    # C2: the summary line carries the remaining count; a count above the gap prints, within it does not
    def test_remaining_count_above_gap_prints_one_line(self):
        self.set_settings({PARALLEL_HINT_GAP_KEY: 1})
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 2), self.task(3, "src/c.py", 2)]
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1, "one summary line for all remaining pairs")
        self.assertIn("2 task pair(s)", got[0])
        self.assertIn(f"{PARALLEL_HINT_GAP_KEY} allows 1", got[0])

    def test_remaining_count_within_gap_prints_nothing(self):
        self.set_settings({PARALLEL_HINT_GAP_KEY: 2})
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 2), self.task(3, "src/c.py", 2)]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    # C3: same-wave tasks never share a Predicted path (real overlap check, both outcomes)
    def test_same_wave_tasks_with_disjoint_paths_pass_overlap_check(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 1)]
        self.assertEqual(plan_check_publish.overlap_problems(self.d, ents), [])

    def test_same_wave_tasks_sharing_a_path_fail_overlap_check(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/a.py", 1)]
        self.assertNotEqual(plan_check_publish.overlap_problems(self.d, ents), [])
