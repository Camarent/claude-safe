"""plan_convert.convert_stage_to_phases: a single stage over phase_size is cut into phases; task ids and task files survive."""

import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_convert
from pipeline.configuration import PHASES_DIR, PLAN_FILE, TASKS_FILE
from pipeline.configuration.limits import PHASE_CONVERT_MIN_TASKS
from pipeline.plan_check_feature import check_feature
from pipeline.plan_files import read_entries
from pipeline.plan_phases import PlanError, feature_dir, read_phases

FEATURE = "feat"
PHASE_SIZE = 20  # the default phase_size of pipeline.defaults: a stage over this many tasks is converted


def task_text(n, wave, paths, depends=()):
    lines = [
        f"# task-{n}: work {n}",
        f"Wave: W{wave}",
        f"Predicted paths: {', '.join(paths)}",
        "Test: scripts/dev.sh test test_work.py",
        f"Done: work {n} is done",
    ]
    if depends:
        lines.append(f"Depends: {', '.join(depends)}")
    return "\n".join(lines) + "\n"


def tasks_md(specs):
    """specs: [(n, wave, depends)] -> the root TASKS.md text: one bullet per task and the Graph section."""
    bullets = []
    for n, wave, depends in specs:
        dep = f" - depends: {', '.join(depends)}" if depends else ""
        bullets.append(f"- task-{n} work {n} - review: wave W{wave}{dep}")
    waves = sorted({w for _, w, _ in specs})
    graph = " | ".join(f"wave {w}: " + ", ".join(f"task-{n}" for n, wv, _ in specs if wv == w) for w in waves)
    return "# Tasks\n\n## Tasks\n" + "\n".join(bullets) + f"\n\n## Graph\n{graph}\n"


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.a = SimpleNamespace(dir=self.root, feature=FEATURE)
        self.d = feature_dir(self.a)
        os.makedirs(self.d)

    def write_stage(self, specs, paths_of):
        """Write the root TASKS.md and every task-N.md of SPECS; PATHS_OF(n) gives the Predicted paths of task N."""
        with open(os.path.join(self.d, TASKS_FILE), "w", encoding="utf-8") as f:
            f.write(tasks_md(specs))
        for n, wave, depends in specs:
            with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
                f.write(task_text(n, wave, paths_of(n), depends))

    def originals(self, specs):
        out = {}
        for n, _, _ in specs:
            with open(os.path.join(self.d, f"task-{n}.md"), encoding="utf-8") as f:
                out[f"task-{n}"] = f.read()
        return out

    def convert(self) -> list[str]:
        """Convert the stage; the stage must be over phase_size, so the result is the phase folder names."""
        names = plan_convert.convert_stage_to_phases(self.a)
        self.assertIsNotNone(names)
        return names or []

    def phase_task_ids(self, names):
        ids = []
        for name in names:
            folder = os.path.join(self.d, PHASES_DIR, name)
            ids += [f[: -len(".md")] for f in os.listdir(folder) if f.startswith("task-") and f.endswith(".md")]
        return ids

    def two_wave_specs(self):
        """22 tasks: wave 1 holds tasks 1-12, wave 2 holds 13-22; task 13 depends on task 12 (a cross-phase id)."""
        return [(n, 1, []) for n in range(1, 13)] + [(n, 2, ["task-12"] if n == 13 else []) for n in range(13, 23)]

    def test_twenty_two_task_stage_keeps_the_same_task_ids(self):
        specs = self.two_wave_specs()
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        before = self.originals(specs)
        names = self.convert()
        self.assertEqual(len(names), 2)
        self.assertEqual(sorted(self.phase_task_ids(names)), sorted(before))

    def test_moved_task_files_keep_their_bytes_except_the_cross_phase_depends(self):
        specs = self.two_wave_specs()
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        before = self.originals(specs)
        names = self.convert()
        for name in names:
            for tid in [e["id"] for e in read_entries(os.path.join(self.d, PHASES_DIR, name))]:
                with open(os.path.join(self.d, PHASES_DIR, name, f"{tid}.md"), encoding="utf-8") as f:
                    now = f.read()
                expected = before[tid]
                if tid == "task-13":
                    expected = "".join(ln for ln in expected.splitlines(keepends=True) if not ln.startswith("Depends:"))
                self.assertEqual(now, expected, tid)

    def test_conversion_leaves_no_backup_folder_and_no_root_task_file(self):
        specs = self.two_wave_specs()
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        plan_convert.convert_stage_to_phases(self.a)
        self.assertEqual(sorted(os.listdir(self.d)), sorted([PHASES_DIR, PLAN_FILE]))

    def test_plan_has_the_none_line_and_phases_depend_on_the_one_before(self):
        specs = self.two_wave_specs()
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        names = self.convert()
        with open(os.path.join(self.d, PLAN_FILE), encoding="utf-8") as f:
            plan = f.read()
        self.assertIn("- none: converted from a single-stage plan", plan)
        rows = read_phases(self.a)
        self.assertEqual([r["dir"] for r in rows], names)
        self.assertEqual(rows[0]["depends"], [])
        self.assertEqual(rows[1]["depends"], [names[0]])
        self.assertEqual([r["tasks"] for r in rows], [12, 10])

    def test_cross_phase_depends_bullet_is_dropped(self):
        specs = self.two_wave_specs()
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        names = self.convert()
        second = read_entries(os.path.join(self.d, PHASES_DIR, names[1]))
        self.assertEqual([e["depends"] for e in second if e["id"] == "task-13"], [[]])

    def test_feature_check_of_the_converted_folder_has_no_limit_problem(self):
        specs = self.two_wave_specs()
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        plan_convert.convert_stage_to_phases(self.a)
        _, problems = check_feature(self.a, self.d)
        limit = [p for p in problems if "limit" in p or "phase-size" in p or "not yet started" in p]
        self.assertEqual(limit, [])

    def test_wave_bigger_than_phase_size_is_cut_by_path_groups(self):
        specs: list[tuple[int, int, list[str]]] = [(n, 1, []) for n in range(1, 26)]
        group_of = {n: (n - 1) % 5 for n in range(1, 26)}  # five groups of five tasks, each sharing one path
        self.write_stage(specs, lambda n: [f"pkg/g{group_of[n]}.py"])
        before = self.originals(specs)
        names = self.convert()
        self.assertEqual(sorted(self.phase_task_ids(names)), sorted(before))
        for name in names:
            ids = [e["id"] for e in read_entries(os.path.join(self.d, PHASES_DIR, name))]
            self.assertLessEqual(len(ids), PHASE_SIZE)
            self.assertEqual(len({group_of[int(i[5:])] for i in ids}), len(ids) // 5)

    def test_short_last_chunk_is_rebalanced_so_every_phase_meets_the_min_size(self):
        specs: list[tuple[int, int, list[str]]] = [(n, 1, []) for n in range(1, 22)]
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        before = self.originals(specs)
        names = self.convert()
        sizes = [r["tasks"] for r in read_phases(self.a)]
        self.assertEqual(sizes, [11, 10])
        for size in sizes:
            self.assertGreaterEqual(size, PHASE_CONVERT_MIN_TASKS)
            self.assertLessEqual(size, PHASE_SIZE)
        self.assertEqual(sorted(self.phase_task_ids(names)), sorted(before))

    def test_stage_already_inside_a_phases_folder_is_refused(self):
        self.a = SimpleNamespace(dir=self.root, feature=f"{FEATURE}/{PHASES_DIR}/01-tasks-1-22")
        self.d = feature_dir(self.a)
        os.makedirs(self.d)
        self.write_stage(self.two_wave_specs(), lambda n: [f"pkg/t{n}.py"])
        with self.assertRaises(PlanError):
            plan_convert.convert_stage_to_phases(self.a)

    def test_stage_within_phase_size_is_not_converted(self):
        specs: list[tuple[int, int, list[str]]] = [(n, 1, []) for n in range(1, 16)]
        self.write_stage(specs, lambda n: [f"pkg/t{n}.py"])
        self.assertIsNone(plan_convert.convert_stage_to_phases(self.a))
        self.assertTrue(os.path.exists(os.path.join(self.d, TASKS_FILE)))
        self.assertFalse(os.path.exists(os.path.join(self.d, PHASES_DIR)))


if __name__ == "__main__":
    unittest.main()
