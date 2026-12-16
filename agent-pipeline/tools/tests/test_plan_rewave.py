"""cs-plan rewave: a late task moves to its earliest wave; a move that breaks a conflict or depends rule is refused (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.plan_files import read_entries, read_text
from pipeline.plan_late_wave import late_wave_problems
from pipeline.plan_phases import PlanError
from pipeline.plan_rewave import rewave

LATE_TASK = "task-3"


class RewaveTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="synthetic-rewave-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def stage(self, rows):
        """rows: (n, paths, wave, depends) per task; writes TASKS.md and one task file each."""
        bullets: list[str] = []
        graph: dict[int, list[str]] = {}
        for n, paths, wave, depends in rows:
            dep = f" - depends: {','.join(f'task-{x}' for x in depends)}" if depends else ""
            bullets.append(f"- task-{n} T{n} - review: wave W{wave}{dep}")
            graph.setdefault(wave, []).append(f"task-{n}")
            with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
                f.write(f"# task-{n}: T{n}\nWave: W{wave}\nPredicted paths: {paths}\n")
        glines = " | ".join(f"wave {w}: " + ", ".join(graph[w]) for w in sorted(graph))
        with open(os.path.join(self.d, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("## Tasks\n" + "\n".join(bullets) + f"\n\n## Graph\n{glines}\n")

    def test_late_task_moves_to_earliest_wave(self):
        # task-3 depends on task-1 (wave 1), so its earliest wave is 2; task-2 holds wave 2 for its overlap
        self.stage([(1, "src/a.py", 1, []), (2, "src/a.py", 2, []), (3, "src/c.py", 3, [1])])
        self.assertEqual(rewave(self.d, LATE_TASK), [(LATE_TASK, 3, 2)])
        self.assertEqual([(e["id"], e["wave"]) for e in read_entries(self.d)], [("task-1", 1), ("task-2", 2), (LATE_TASK, 2)])
        self.assertIn("Wave: W2\n", read_text(os.path.join(self.d, f"{LATE_TASK}.md")))
        self.assertIn(f"## Graph\nwave 1: task-1 | wave 2: task-2, {LATE_TASK}\n", read_text(os.path.join(self.d, "TASKS.md")))
        self.assertEqual(late_wave_problems(self.d, read_entries(self.d)), [])

    def test_conflict_with_target_wave_task_is_refused(self):
        # task-2 sits in wave 2 on the path task-3 needs; task-3 may not join it
        self.stage([(1, "src/a.py", 1, []), (2, "src/k.py", 2, []), (3, "src/k.py", 3, [1])])
        before = read_text(os.path.join(self.d, "TASKS.md"))
        with self.assertRaisesRegex(PlanError, "shares Predicted paths with task-2 in wave 2"):
            rewave(self.d, LATE_TASK)
        self.assertEqual(read_text(os.path.join(self.d, "TASKS.md")), before)

    def test_move_ahead_of_depends_target_is_refused(self):
        # task-3 depends on task-2; its earliest wave 2 is the wave of task-2, so it may not move there
        self.stage([(1, "src/a.py", 1, []), (2, "src/b.py", 2, []), (3, "src/c.py", 3, [2])])
        with self.assertRaisesRegex(PlanError, "goes ahead of its depends target task-2 in wave 2"):
            rewave(self.d, LATE_TASK)
        self.assertIn("Wave: W3\n", read_text(os.path.join(self.d, f"{LATE_TASK}.md")))

    def test_task_file_without_wave_line_is_refused(self):
        # task-3 is late, but its file has no Wave line: rewave must refuse before writing anything
        self.stage([(1, "src/a.py", 1, []), (2, "src/a.py", 2, []), (3, "src/c.py", 3, [1])])
        task_md = os.path.join(self.d, f"{LATE_TASK}.md")
        with open(task_md, "w", encoding="utf-8") as f:
            f.write(f"# {LATE_TASK}: T3\nPredicted paths: src/c.py\n")
        before = read_text(os.path.join(self.d, "TASKS.md"))
        with self.assertRaisesRegex(PlanError, "has no 'Wave: W<n>' line"):
            rewave(self.d, LATE_TASK)
        self.assertEqual(read_text(os.path.join(self.d, "TASKS.md")), before)
        self.assertNotIn("Wave:", read_text(task_md))

    def test_rewave_all_moves_late_tasks_and_is_idempotent(self):
        self.stage([(1, "src/a.py", 1, []), (2, "src/b.py", 2, []), (3, "src/c.py", 3, [2])])
        self.assertEqual(rewave(self.d), [("task-2", 2, 1), (LATE_TASK, 3, 2)])
        self.assertEqual(late_wave_problems(self.d, read_entries(self.d)), [])
        snapshot = read_text(os.path.join(self.d, "TASKS.md"))
        self.assertEqual(rewave(self.d), [])
        self.assertEqual(read_text(os.path.join(self.d, "TASKS.md")), snapshot)
