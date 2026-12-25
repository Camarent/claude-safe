"""Characterization pins for the plan_files split: every name stays importable from pipeline.plan_files, the phase functions keep their behaviour on fixtures, and plan_files / plan_phases stay under 500 lines."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import plan_files
from pipeline.configuration import WORK_DIR

PIPE = os.path.join(TOOLS, "pipeline")

NAMES = (
    "QRUN",
    "QRUN_HEAD",
    "CHECKLIST_HEAD",
    "section_body",
    "checklist_items",
    "_EXPECTED_RE",
    "acceptance_items",
    "PHASE_HEAD",
    "PlanError",
    "stage_of",
    "feature_dir",
    "stage_dir",
    "csv",
    "cell",
    "overlap",
    "plan_path",
    "init_plan",
    "read_phases",
    "_is_phase_dir",
    "parse_phase_rows",
    "is_mid_phase",
    "is_last_phase",
    "FINISH_RE",
    "PATH_DIRS",
    "PATH_NAME",
    "PATH_FILE",
    "is_finish_dir",
    "is_finish_phase",
    "is_later_phase",
    "earlier_phase_tasks_mds",
    "next_phase_no",
    "ensure_finish",
    "_refuse_started",
    "_place",
    "insert_phase",
    "insert_before",
    "write_phases",
    "phase_ref",
    "_depends_reach",
    "phases_ordered",
    "next_open_phase",
    "started_tasks",
    "tasks_path",
    "ROW_TYPE",
    "BULLET",
    "read_entries",
    "bullet",
    "graph_line",
    "_sections_after_graph",
    "write_tasks",
    "FLAGS_LINE_RE",
    "UI_TOKEN_RE",
    "NO_UI_RE",
    "UI_YES_RE",
    "UI_NO_RE",
    "TITLE_UI_YES_RE",
    "declared_ui",
    "title_says_ui",
    "mark_ui",
    "init_stage",
    "PATH_ITEM_RE",
    "LINE_EXTS",
    "ANNOT_RE",
    "path_modes",
    "paths_in",
    "is_line_based",
    "wave_conflict",
    "AFFECTED_RE",
    "task_affected_tests",
    "TASK_TYPES",
    "task_type",
    "task_type_of",
    "task_inputs",
    "task_outputs",
    "task_paths",
    "task_path_modes",
    "TASK_FIELDS",
    "with_qrun",
    "set_task_field",
    "add_test_line",
    "depends_line",
    "set_depends_line",
)

PHASES_TEXT = (
    "| phase | goal | done_when | depends | paths | status | tasks |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 01-a | goal a | done a | | src/a.py | done | 3 |\n"
    "| 02-b | goal b | done b | 01-a | | todo |\n"
)


def _phase(dir_, depends=(), status="todo"):
    return {"dir": dir_, "goal": "g", "done_when": "d", "depends": list(depends), "paths": [], "status": status, "tasks": 0}


class ExportedNamesTest(unittest.TestCase):
    def test_every_name_importable_from_plan_files(self):
        missing = [n for n in NAMES if not hasattr(plan_files, n)]
        self.assertEqual(missing, [])


class PhaseFixtureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args = SimpleNamespace(dir=tmp.name, feature="feat")
        self.root = os.path.join(tmp.name, WORK_DIR, "feat")
        os.makedirs(os.path.join(self.root, "phases"))
        Path(self.root, "Plan.md").write_text(PHASES_TEXT, encoding="utf-8")

    def test_parse_phase_rows(self):
        self.assertEqual(
            plan_files.parse_phase_rows(PHASES_TEXT),
            [
                {"dir": "01-a", "goal": "goal a", "done_when": "done a", "depends": [], "paths": ["src/a.py"], "status": "done", "tasks": 3},
                {"dir": "02-b", "goal": "goal b", "done_when": "done b", "depends": ["01-a"], "paths": [], "status": "todo", "tasks": 0},
            ],
        )

    def test_phase_ref_by_full_or_suffix_name(self):
        phases = plan_files.parse_phase_rows(PHASES_TEXT)
        self.assertEqual(self._dir(plan_files.phase_ref(phases, "02-b")), "02-b")
        self.assertEqual(self._dir(plan_files.phase_ref(phases, "b")), "02-b")
        self.assertIsNone(plan_files.phase_ref(phases, "zz"))

    def test_next_open_phase_waits_for_depends(self):
        phases = [_phase("01-a"), _phase("02-b", ["01-a"])]
        self.assertEqual(self._dir(plan_files.next_open_phase(phases)), "01-a")
        phases[0]["status"] = "done"
        self.assertEqual(self._dir(plan_files.next_open_phase(phases)), "02-b")

    @staticmethod
    def _dir(phase):
        assert phase is not None  # the fixture always has this phase
        return phase["dir"]

    def test_insert_phase_renumbers_finish_and_adds_depends(self):
        phases = [_phase("01-a"), _phase("02-finish", ["01-a"])]
        out = plan_files.insert_phase(self.args, phases, _phase("x"), after="a")
        self.assertEqual([p["dir"] for p in out], ["01-a", "02-x", "03-finish"])
        self.assertEqual(out[2]["depends"], ["01-a", "02-x"])


class TaskTextFixtureTest(unittest.TestCase):
    def test_path_modes_reads_annotations_and_quotes(self):
        text = 'Predicted paths: a.jsonl (rows), "b, c.tsv (mass)", d.py\n'
        self.assertEqual(plan_files.path_modes(text), [("a.jsonl", "rows"), ("b, c.tsv", "mass"), ("d.py", "")])

    def test_empty_predicted_paths_does_not_read_the_next_line(self):
        self.assertEqual(plan_files.path_modes("Predicted paths: \nAffected tests: test_a.py\n"), [])

    def test_graph_line_groups_by_wave(self):
        entries = [{"id": "alpha", "wave": 1}, {"id": "beta", "wave": 1}, {"id": "gamma", "wave": 2}]
        self.assertEqual(plan_files.graph_line(entries), "wave 1: alpha, beta | wave 2: gamma")


class FileSizeTest(unittest.TestCase):
    def test_plan_files_and_plan_phases_under_500_lines(self):
        for name in ("plan_files.py", "plan_phases.py"):
            with self.subTest(name=name):
                lines = Path(PIPE, name).read_text(encoding="utf-8").splitlines()
                self.assertLess(len(lines), 500)


if __name__ == "__main__":
    unittest.main()
