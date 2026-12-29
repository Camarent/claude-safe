"""Early plan state record: the digest covers the Plan.md row fields only, a record reads back,
an unreadable record reads as failed, and the start gate blocks a stage folder that holds a record."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import early_plan_state, plan_start_gate
from pipeline.configuration import EARLY_PLAN_FAILED, EARLY_PLAN_FILE, EARLY_PLAN_PLANNED, EARLY_PLAN_PLANNING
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


if __name__ == "__main__":
    unittest.main()
