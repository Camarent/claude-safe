"""Wave-chain check (`wave-chain:` error) and orphan task check (`orphan-task:` error), on synthetic stage folders only."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage
from pipeline.configuration import WORK_DIR
from pipeline.plan_problem import ERROR, KIND_LEVELS, Problem
from pipeline.plan_wave_chain import ORPHAN_KIND, WAVE_CHAIN_KIND, orphan_problems, wave_chain_problems


class WaveChainTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-wave-chain-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, wave, depends=()):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n")
        return {"id": f"task-{n}", "wave": wave, "depends": [f"task-{x}" for x in depends]}

    def kinds(self, probs):
        return [Problem.parse(p).kind for p in probs]

    def test_conflict_without_depends_is_error(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/a.py", 2)]
        got = wave_chain_problems(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertEqual(Problem.parse(got[0]).kind, WAVE_CHAIN_KIND)
        for part in ("task-1", "task-2", "src/a.py"):
            self.assertIn(part, got[0])
        self.assertEqual(plan_check.errors_of(got), got, "a wave-chain line fails the check")

    def test_direct_depends_is_no_error(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/a.py", 2, depends=[1])]
        self.assertEqual(wave_chain_problems(self.d, ents), [])

    def test_transitive_depends_is_no_error(self):
        # task-3 reaches task-1 only through task-2
        ents = [
            self.task(1, "src/a.py", 1),
            self.task(2, "src/b.py", 2, depends=[1]),
            self.task(3, "src/a.py", 3, depends=[2]),
        ]
        self.assertEqual(wave_chain_problems(self.d, ents), [])

    def test_no_shared_path_is_no_error(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 2)]
        self.assertEqual(wave_chain_problems(self.d, ents), [])

    def test_same_wave_is_no_error(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/a.py", 1)]
        self.assertEqual(wave_chain_problems(self.d, ents), [])

    def test_orphan_task_file_is_error_naming_the_dropped_id(self):
        self.task(1, "src/a.py", 1)
        self.task(2, "src/b.py", 1)
        self.task(3, "src/c.py", 2)
        ents = [{"id": "task-1", "wave": 1, "depends": []}, {"id": "task-2", "wave": 1, "depends": []}]
        got = orphan_problems(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertEqual(Problem.parse(got[0]).kind, ORPHAN_KIND)
        self.assertIn("task-3", got[0])
        self.assertNotIn("task-1", got[0])
        self.assertEqual(plan_check.errors_of(got), got)

    def test_other_file_names_are_not_task_files(self):
        self.task(1, "src/a.py", 1)
        for name in ("report-a62.md", "task-2-notes.md", "task-x.md", "notes.txt"):
            with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
                f.write("# decoy\n")
        ents = [{"id": "task-1", "wave": 1, "depends": []}]
        self.assertEqual(orphan_problems(self.d, ents), [])

    def test_listed_tasks_are_no_orphans(self):
        ents = [self.task(1, "src/a.py", 1), self.task(2, "src/b.py", 2, depends=[1])]
        self.assertEqual(orphan_problems(self.d, ents), [])

    def test_kinds_are_errors(self):
        self.assertEqual(KIND_LEVELS[WAVE_CHAIN_KIND], ERROR)
        self.assertEqual(KIND_LEVELS[ORPHAN_KIND], ERROR)

    def test_check_stage_mounts_both_kinds(self):
        # a stage in a repo with no claude-safe files: TASKS.md lists task-1 and task-2 (no depends); task-3 is an orphan file
        with open(os.path.join(self.d, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("## Tasks\n- [ ] task-1 stage - owner: haiku - review: wave W1, haiku\n- [ ] task-2 stage - owner: haiku - review: wave W2, haiku\n")
        self.task(1, "src/a.py", 1)
        self.task(2, "src/a.py", 2)
        self.task(3, "src/c.py", 2)
        _, probs = plan_check_stage.check_stage(self.d, repo=self.root)
        got = self.kinds(probs)
        self.assertIn(WAVE_CHAIN_KIND, got)
        self.assertIn(ORPHAN_KIND, got)
