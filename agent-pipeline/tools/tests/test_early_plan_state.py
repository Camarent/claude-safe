"""Early plan state record: the digest covers the Plan.md row fields only, a record reads back,
an unreadable record reads as failed, and the start gate blocks a stage folder that holds a record."""

import contextlib
import io
import json
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, early_plan_state, plan_start_gate, pr_body
from pipeline.configuration import (
    EARLY_PLAN_FAILED,
    EARLY_PLAN_FILE,
    EARLY_PLAN_PLANNED,
    EARLY_PLAN_PLANNING,
    PLAN_BACKUP_DIR,
    PLAN_FILE,
    TASKS_FILE,
    WORK_DIR,
)
from tests.support.tmpdirs import tracked_mkdtemp

ROW = {"goal": "plan the next phase", "done_when": "the tests pass", "depends": ["01-a"], "paths": ["x/a.py"], "status": "todo", "tasks": 3}
STATE = early_plan_state.EarlyPlanState(planned_from="abc123", digest="d" * 64, status=EARLY_PLAN_PLANNED, planner_pid=4242)


class RowDigestTest(unittest.TestCase):
    def test_status_and_tasks_do_not_change_the_digest(self):
        changed = dict(ROW, status="done", tasks=9)
        self.assertEqual(early_plan_state.row_digest(ROW), early_plan_state.row_digest(changed))

    def test_goal_change_changes_the_digest(self):
        self.assertNotEqual(early_plan_state.row_digest(ROW), early_plan_state.row_digest(dict(ROW, goal="another goal")))

    def test_paths_change_changes_the_digest(self):
        self.assertNotEqual(early_plan_state.row_digest(ROW), early_plan_state.row_digest(dict(ROW, paths=["x/b.py"])))

    def test_missing_field_counts_as_empty(self):
        self.assertEqual(early_plan_state.row_digest({}), early_plan_state.row_digest({"goal": "", "done_when": "", "depends": "", "paths": ""}))


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def test_no_record_reads_as_none(self):
        self.assertFalse(early_plan_state.holds_record(self.d))
        self.assertIsNone(early_plan_state.read_record(self.d))

    def test_written_record_reads_back(self):
        early_plan_state.write_record(self.d, STATE)
        self.assertTrue(early_plan_state.holds_record(self.d))
        self.assertEqual(early_plan_state.read_record(self.d), STATE)

    def test_record_file_name_is_the_setting(self):
        early_plan_state.write_record(self.d, STATE)
        self.assertTrue(os.path.isfile(os.path.join(self.d, EARLY_PLAN_FILE)))

    def test_planning_status_round_trips(self):
        state = early_plan_state.EarlyPlanState(planned_from="abc", digest="", status=EARLY_PLAN_PLANNING, planner_pid=1)
        early_plan_state.write_record(self.d, state)
        self.assertEqual(early_plan_state.read_record(self.d), state)

    def _write_text(self, text):
        with open(os.path.join(self.d, EARLY_PLAN_FILE), "w", encoding="utf-8") as fh:
            fh.write(text)

    def _read_status(self):
        state = early_plan_state.read_record(self.d)
        assert state is not None, "a written record must read back"
        return state.status

    def test_unreadable_json_reads_as_failed(self):
        self._write_text("{not json")
        self.assertEqual(self._read_status(), EARLY_PLAN_FAILED)

    def test_unknown_status_reads_as_failed(self):
        self._write_text(json.dumps({"planned_from": "a", "digest": "b", "status": "maybe", "planner_pid": 1}))
        self.assertEqual(self._read_status(), EARLY_PLAN_FAILED)

    def test_wrong_field_type_reads_as_failed(self):
        self._write_text(json.dumps({"planned_from": "a", "digest": "b", "status": EARLY_PLAN_PLANNED, "planner_pid": "1"}))
        self.assertEqual(self._read_status(), EARLY_PLAN_FAILED)

    def test_record_that_is_not_an_object_reads_as_failed(self):
        self._write_text("[1, 2]")
        self.assertEqual(self._read_status(), EARLY_PLAN_FAILED)


class StartGateRecordTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def test_folder_without_record_may_start(self):
        self.assertEqual(plan_start_gate.start_block_lines(self.d), [])

    def test_folder_with_record_is_blocked(self):
        early_plan_state.write_record(self.d, STATE)
        lines = plan_start_gate.start_block_lines(self.d)
        self.assertEqual(len(lines), 1)
        self.assertIn(self.d, lines[0])

    def test_folder_with_unreadable_record_is_blocked(self):
        with open(os.path.join(self.d, EARLY_PLAN_FILE), "w", encoding="utf-8") as fh:
            fh.write("garbage")
        self.assertTrue(plan_start_gate.start_block_lines(self.d))


class SettleAtPhaseStartTest(unittest.TestCase):
    def setUp(self):
        self.folder = tracked_mkdtemp()
        self.tasks = os.path.join(self.folder, TASKS_FILE)
        self.backup = os.path.join(self.folder, PLAN_BACKUP_DIR, "01")

    def _write_plan(self):
        for name in (TASKS_FILE, "task-1.md"):
            with open(os.path.join(self.folder, name), "w", encoding="utf-8") as fh:
                fh.write("plan\n")

    def _record(self, status):
        early_plan_state.write_record(self.folder, early_plan_state.EarlyPlanState(planned_from="abc", digest="d", status=status, planner_pid=1))

    def test_no_record_keeps_the_plan(self):
        self._write_plan()
        cli_feature.settle_early_plan(self.folder)
        self.assertTrue(os.path.isfile(self.tasks))
        self.assertFalse(os.path.exists(self.backup))

    def test_planned_record_keeps_the_plan_and_removes_the_record(self):
        self._write_plan()
        self._record(EARLY_PLAN_PLANNED)
        cli_feature.settle_early_plan(self.folder)
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertTrue(os.path.isfile(self.tasks))
        self.assertFalse(os.path.exists(self.backup))

    def test_planning_record_moves_the_plan_away_and_removes_the_record(self):
        self._write_plan()
        self._record(EARLY_PLAN_PLANNING)
        cli_feature.settle_early_plan(self.folder)
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertFalse(os.path.exists(self.tasks))
        self.assertTrue(os.path.isfile(os.path.join(self.backup, TASKS_FILE)))

    def test_failed_record_moves_the_plan_away_and_removes_the_record(self):
        self._write_plan()
        self._record(EARLY_PLAN_FAILED)
        cli_feature.settle_early_plan(self.folder)
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertFalse(os.path.exists(self.tasks))
        self.assertTrue(os.path.isfile(os.path.join(self.backup, "task-1.md")))

    def test_unreadable_record_moves_the_plan_away(self):
        self._write_plan()
        with open(os.path.join(self.folder, EARLY_PLAN_FILE), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        cli_feature.settle_early_plan(self.folder)
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertFalse(os.path.exists(self.tasks))


class DryFeatureRecordTest(unittest.TestCase):
    def test_phase_with_record_reads_as_not_planned(self):
        root = tracked_mkdtemp()
        feature = "feat"
        phase_folder = os.path.join(root, WORK_DIR, feature, "phases", "01-a")
        os.makedirs(phase_folder)
        with open(os.path.join(root, WORK_DIR, feature, PLAN_FILE), "w", encoding="utf-8") as fh:
            fh.write("| phase | goal | done when | depends | paths | status | tasks |\n| 01-a | one | the tests pass |  |  | todo | 2 |\n")
        with open(os.path.join(phase_folder, TASKS_FILE), "w", encoding="utf-8") as fh:
            fh.write("plan\n")
        early_plan_state.write_record(phase_folder, STATE)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli_feature._dry_feature(types.SimpleNamespace(dir=root, feature=feature), types.SimpleNamespace(dir=root, feature=feature))
        self.assertIn("NOT PLANNED", out.getvalue())


class SummarySkipsRecordPhaseTest(unittest.TestCase):
    def test_phase_with_record_leaves_its_tasks_out_of_the_summary(self):
        root = tracked_mkdtemp()
        feat = os.path.join(root, WORK_DIR, "feat")
        os.makedirs(os.path.join(feat, "phases", "01-a"))
        os.makedirs(os.path.join(feat, "phases", "02-b"))
        with open(os.path.join(feat, PLAN_FILE), "w", encoding="utf-8") as fh:
            fh.write("# Plan: feat\n\n## Goal\nthe whole feature\n")
        with open(os.path.join(feat, "phases", "01-a", TASKS_FILE), "w", encoding="utf-8") as fh:
            fh.write("Goal: one\n- task-1 alpha - review: wave W1\n")
        with open(os.path.join(feat, "phases", "02-b", TASKS_FILE), "w", encoding="utf-8") as fh:
            fh.write("Goal: two\n- task-2 beta - review: wave W1\n")
        early_plan_state.write_record(os.path.join(feat, "phases", "02-b"), STATE)
        tasks = pr_body._summary_source(root, "feat/phases/02-b")[1]
        self.assertEqual([title for _, title in tasks], ["alpha"])


if __name__ == "__main__":
    unittest.main()
