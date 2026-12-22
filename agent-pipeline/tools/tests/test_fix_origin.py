"""Step kind reader: the event's kind field wins, the step id prefix is the fallback, and a report reads the kind of its dispatch by id."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps_fields
from pipeline.configuration import (
    EV_DISPATCH,
    EV_REPORT,
    KIND_AUDIT,
    KIND_FIX_PLAN,
    KIND_MERGE,
    KIND_OTHER,
)


class KindOfTaskTest(unittest.TestCase):
    def test_prefix_gives_kind(self):
        cases = {
            "fix-plan-2": KIND_FIX_PLAN,
            "audit-sec-2": KIND_AUDIT,
            "audit-arch-opus": KIND_AUDIT,
            "merge-w1-3": KIND_MERGE,
            "dev-1": KIND_OTHER,
        }
        for task_id, want in cases.items():
            with self.subTest(task_id=task_id):
                self.assertEqual(steps_fields.kind_of_task(task_id), want)

    def test_none_or_empty_is_other(self):
        self.assertEqual(steps_fields.kind_of_task(None), KIND_OTHER)
        self.assertEqual(steps_fields.kind_of_task(""), KIND_OTHER)


class StepKindTest(unittest.TestCase):
    def test_field_beats_reworded_step_id(self):
        e = {"ev": EV_DISPATCH, "id": "d1", "task": "reworded-step", "kind": KIND_FIX_PLAN}
        self.assertEqual(steps_fields.step_kind(e), KIND_FIX_PLAN)

    def test_field_absent_gives_prefix_result(self):
        e = {"ev": EV_DISPATCH, "id": "d1", "task": "audit-ux-1"}
        self.assertEqual(steps_fields.step_kind(e), KIND_AUDIT)

    def test_unknown_field_value_falls_back_to_prefix(self):
        e = {"ev": EV_DISPATCH, "id": "d1", "task": "audit-sec-1", "kind": "bogus"}
        self.assertEqual(steps_fields.step_kind(e), KIND_AUDIT)

    def test_non_string_field_and_no_task_fall_back_to_id(self):
        e = {"ev": EV_DISPATCH, "id": "fix-plan-9", "task": None, "kind": 5}
        self.assertEqual(steps_fields.step_kind(e), KIND_FIX_PLAN)

    def test_non_string_task_id_does_not_raise(self):
        e = {"ev": EV_DISPATCH, "id": 7, "task": 42}
        self.assertEqual(steps_fields.step_kind(e), KIND_OTHER)

    def test_report_reads_kind_of_its_dispatch_by_id(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "d1", "task": "reworded-step", "kind": KIND_AUDIT},
            {"ev": EV_REPORT, "id": "d1", "task": "fix-plan-1"},
        ]
        kinds = steps_fields.dispatch_kinds(evs)
        self.assertEqual(steps_fields.step_kind(evs[1], kinds), KIND_AUDIT)

    def test_report_without_dispatch_kind_falls_back_to_prefix(self):
        report = {"ev": EV_REPORT, "id": "d2", "task": "fix-plan-1"}
        self.assertEqual(steps_fields.step_kind(report, {}), KIND_FIX_PLAN)
        self.assertEqual(steps_fields.step_kind(report), KIND_FIX_PLAN)

    def test_reordered_report_before_its_dispatch_reads_the_kind(self):
        report = {"ev": EV_REPORT, "id": "d1", "task": "reworded-step"}
        dispatch = {"ev": EV_DISPATCH, "id": "d1", "task": "reworded-step", "kind": KIND_MERGE}
        kinds = steps_fields.dispatch_kinds([report, dispatch])
        self.assertEqual(steps_fields.step_kind(report, kinds), KIND_MERGE)

    def test_retry_dispatches_carry_the_same_kind(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "d1", "task": "fix-plan-1", "kind": KIND_FIX_PLAN},
            {"ev": EV_DISPATCH, "id": "d2", "task": "fix-plan-1", "kind": KIND_FIX_PLAN},
        ]
        kinds = steps_fields.dispatch_kinds(evs)
        self.assertEqual(kinds, {"d1": KIND_FIX_PLAN, "d2": KIND_FIX_PLAN})

    def test_dispatch_kinds_leaves_out_unlisted_values(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "d1", "task": "dev-1", "kind": "bogus"},
            {"ev": EV_DISPATCH, "id": "d2", "task": "dev-2"},
        ]
        self.assertEqual(steps_fields.dispatch_kinds(evs), {})


if __name__ == "__main__":
    unittest.main()
