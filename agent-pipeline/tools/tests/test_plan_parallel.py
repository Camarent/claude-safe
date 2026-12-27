"""Depends-only parallel hints (`parallel:` warning) and the removed late-wave rule (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_check, plan_check_stage
from pipeline.configuration import PARALLEL_HINT_GAP_KEY, WORK_DIR
from pipeline.plan_parallel import PARALLEL_WARN_PREFIX, parallel_candidates
from tests.support.tmpdirs import tracked_mkdtemp

TASK_1 = "task-1"
TASK_2 = "task-2"


class ParallelCandidatesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-parallel-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, depends=(), note=""):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n{note}")
        return {"id": f"task-{n}", "wave": n, "depends": [f"task-{x}" for x in depends]}

    def set_gap(self, gap):
        with open(os.path.join(self.root, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write(f'{{"{PARALLEL_HINT_GAP_KEY}": {gap}}}')

    def test_droppable_edge_warns_at_default_gap(self):
        ents = [self.task(1, "src/a.py"), self.task(2, "src/b.py", depends=[1])]
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(PARALLEL_WARN_PREFIX))
        self.assertIn("1 depends edge(s)", got[0])
        self.assertIn("drop an edge that no code needs", got[0])
        self.assertEqual(plan_check.errors_of(got), [], "a parallel: line never fails a check")

    def test_above_gap_warns(self):
        self.set_gap(1)
        ents = [
            self.task(1, "src/a.py"),
            self.task(2, "src/b.py", depends=[1]),
            self.task(3, "src/c.py"),
            self.task(4, "src/d.py", depends=[3]),
        ]
        got = parallel_candidates(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertIn("2 depends edge(s)", got[0])

    def test_at_gap_is_silent(self):
        self.set_gap(1)
        ents = [self.task(1, "src/a.py"), self.task(2, "src/b.py", depends=[1])]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_shared_path_is_silent(self):
        ents = [self.task(1, "src/a.py"), self.task(2, "src/a.py", depends=[1])]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_dependent_naming_dependency_path_is_silent(self):
        # the dependent file names src/a.py, so the edge is needed by code
        ents = [self.task(1, "src/a.py"), self.task(2, "src/b.py", depends=[1], note="Pattern: src/a.py\n")]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_independent_tasks_are_silent(self):
        ents = [self.task(1, "src/a.py"), self.task(2, "src/b.py")]
        self.assertEqual(parallel_candidates(self.d, ents), [])

    def test_late_task_gives_no_late_wave_line(self):
        # the old rule reported task-5 as late (wave 3, no depends, disjoint wave-1 path); depends-only checks give no late-wave line
        s = tracked_mkdtemp()
        cli_plan.main(["stage-init", "--stage", "S", "--goal", "g", "--dir", s])
        for i, path in ((1, "src/a.py"), (2, "src/b.py"), (3, "src/c.py"), (4, "src/d.py"), (5, "src/e.py")):
            self.assertEqual(
                cli_plan.main(["task", "--stage", "S", "--id", str(i), "--title", f"t{i}", "--paths", path, "--test", "true", "--done", "ok", "--dir", s]),
                0,
            )
        self.assertEqual(cli_plan.main(["edit-task", "--stage", "S", "--id", "2", "--depends", TASK_1, "--dir", s]), 0)
        self.assertEqual(cli_plan.main(["edit-task", "--stage", "S", "--id", "3", "--depends", TASK_2, "--dir", s]), 0)
        probs = plan_check_stage.check_stage(os.path.join(s, ".work", "S"))[1]
        self.assertEqual([p for p in probs if p.startswith("late-wave:")], [])
