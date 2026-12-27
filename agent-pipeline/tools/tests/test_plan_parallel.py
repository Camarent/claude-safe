"""Same-wave candidates (`parallel:` warning) and the unchanged same-wave overlap rule (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_publish
from pipeline.configuration import WORK_DIR
from pipeline.plan_late_wave import late_wave_problems
from pipeline.plan_parallel import PARALLEL_WARN_PREFIX, parallel_candidates

TASK_1 = "task-1"
TASK_2 = "task-2"


class ParallelCandidatesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-parallel-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, wave, depends=()):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n")
        return {"id": f"task-{n}", "wave": wave, "depends": [f"task-{x}" for x in depends]}

    def test_disjoint_paths_no_chain_flagged(self):
        ents = [self.task(1, "src/a.py", 2), self.task(2, "src/b.py", 3)]
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(PARALLEL_WARN_PREFIX))
        self.assertIn("1 task pair(s)", got[0])
        self.assertEqual(plan_check.errors_of(got), [], "a parallel: line never fails a check")

    def test_direct_chain_not_flagged(self):
        ents = [self.task(1, "src/a.py", 2), self.task(2, "src/b.py", 3, depends=[1])]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_transitive_chain_not_flagged(self):
        ents = [
            self.task(1, "src/a.py", 2),
            self.task(2, "src/b.py", 3, depends=[1]),
            self.task(3, "src/c.py", 4, depends=[2]),
        ]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_overlapping_paths_not_flagged(self):
        ents = [self.task(1, "src/a.py", 2), self.task(2, "src/a.py", 3)]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_same_wave_not_flagged(self):
        ents = [self.task(1, "src/a.py", 2), self.task(2, "src/b.py", 2)]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_docs_task_disjoint_flagged(self):
        ents = [self.task(1, "docs/guide.md", 1), self.task(2, "src/b.py", 2)]
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertIn("1 task pair(s)", got[0])

    def test_same_wave_overlap_still_error(self):
        # merge-safety rule unchanged: same-wave overlap is an error, same-wave disjoint is not
        overlap = [self.task(1, "src/a.py", 2), self.task(2, "src/a.py", 2)]
        self.assertEqual(len(plan_check_publish.overlap_problems(self.d, overlap)), 1)
        disjoint = [self.task(1, "src/a.py", 2), self.task(2, "src/b.py", 2)]
        self.assertEqual(plan_check_publish.overlap_problems(self.d, disjoint), [])

    def test_late_task_kept_by_chain_gives_no_hint(self):
        # task-3 sits in wave 3 because its depends chain (task-1 -> task-2 -> task-3) needs it there: no hint with the disjoint wave-1 task-4
        ents = [
            self.task(1, "src/a.py", 1),
            self.task(2, "src/b.py", 2, depends=[1]),
            self.task(3, "src/c.py", 3, depends=[2]),
            self.task(4, "src/d.py", 1),
        ]
        self.assertEqual(parallel_candidates(self.d, ents), [])
        self.assertEqual(late_wave_problems(self.d, ents), [])

    def test_movable_late_task_errors_and_hints(self):
        # task-5 has no depends and a disjoint path: wave 1 would take it, so late-wave errors and the hint counts it
        ents = [
            self.task(1, "src/a.py", 1),
            self.task(2, "src/b.py", 2, depends=[1]),
            self.task(3, "src/c.py", 3, depends=[2]),
            self.task(4, "src/d.py", 1),
            self.task(5, "src/e.py", 3),
        ]
        late = late_wave_problems(self.d, ents)
        self.assertEqual(len(late), 1)
        self.assertIn("task-5 is in wave 3", late[0])
        self.assertEqual(len(parallel_candidates(self.d, ents)), 1)

    def test_gap_setting_tolerates_remaining_pairs(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 2)]
        with open(os.path.join(self.root, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write('{"parallel_hint_gap": 1}')
        self.assertEqual(parallel_candidates(self.d, ents), [], "one pair within the gap of 1 prints no line")
        ents.append(self.task(3, "src/c.py", 2))
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertIn("2 task pair(s)", got[0])
