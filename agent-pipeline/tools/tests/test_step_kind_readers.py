"""The step-kind readers of graph, providers and audit_phases: the kind field decides, the step id is the fallback."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_problems, providers
from pipeline.audit_phases import audit_report_name
from pipeline.configuration import EV_DISPATCH, EV_REPORT, FIX_PLAN, KIND_AUDIT, KIND_FIX_PLAN
from pipeline.configuration.verdicts import ARCHITECT, DEV

FLAGS_AUDIT = {"test": False, "audit": True}


class RouteOfTest(unittest.TestCase):
    def test_fix_plan_kind_with_reworded_id_gives_fix_plan_route(self):
        # Arrange: a real dispatch id (a7) that carries the kind field
        dispatch = {"ev": EV_DISPATCH, "agent": ARCHITECT, "id": "a7", "kind": KIND_FIX_PLAN}
        # Act / Assert
        self.assertEqual(providers.route_of(dispatch), (FIX_PLAN, None))

    def test_no_kind_field_keeps_old_id_prefix_result(self):
        self.assertEqual(providers.route_of({"agent": ARCHITECT, "id": FIX_PLAN + "-3"}), (FIX_PLAN, None))
        self.assertEqual(providers.route_of({"agent": ARCHITECT, "id": "a7"}), (None, None))

    def test_no_kind_field_reads_task_then_id(self):
        self.assertEqual(providers.route_of({"agent": ARCHITECT, "id": "a7", "task": FIX_PLAN + "-1"}), (FIX_PLAN, None))

    def test_other_kind_keeps_claude_path(self):
        self.assertEqual(providers.route_of({"agent": ARCHITECT, "id": FIX_PLAN + "-3", "kind": KIND_AUDIT}), (None, None))

    def test_dev_route_unchanged(self):
        self.assertEqual(providers.route_of({"agent": DEV, "id": "a2", "model": "x"}), (DEV, 1))


class DoneMessageTest(unittest.TestCase):
    def test_audit_kind_with_reworded_task_counts_as_audits(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "a4", "kind": KIND_AUDIT},
            {"ev": EV_REPORT, "id": "a4", "task": "review-round"},
        ]
        msg = graph._done_message([{"id": "task-1"}], FLAGS_AUDIT, evs)
        self.assertIn("audits clean", msg)

    def test_no_kind_field_keeps_old_audit_prefix_result(self):
        evs = [{"ev": EV_REPORT, "id": "a4", "task": "audit-sec-1"}]
        msg = graph._done_message([{"id": "task-1"}], FLAGS_AUDIT, evs)
        self.assertIn("audits clean", msg)

    def test_retry_sequence_keeps_kind_of_each_dispatch(self):
        # a2 is a retry of a1 (blocked): each dispatch id keeps its own kind
        evs = [
            {"ev": EV_DISPATCH, "id": "a1", "kind": KIND_AUDIT},
            {"ev": EV_REPORT, "id": "a1", "task": "x", "verdict": "BLOCKED"},
            {"ev": EV_DISPATCH, "id": "a2", "kind": KIND_AUDIT},
            {"ev": EV_REPORT, "id": "a2", "task": "x", "verdict": "DONE"},
        ]
        self.assertIn("audits clean", graph._done_message([{"id": "task-1"}], FLAGS_AUDIT, evs))


class LimitProblemTest(unittest.TestCase):
    TASKS = [{"id": f"task-{n}"} for n in range(1, 13)]  # one more than the limit of 1 and its margin

    def _limit(self, evs):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(graph_problems, "project", return_value={"max_tasks": 1}):
            return graph_problems.limit_problem(SimpleNamespace(dir=tmp), self.TASKS, evs)

    def test_fix_plan_kind_with_reworded_id_lifts_the_limit(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "a1", "kind": KIND_FIX_PLAN},
            {"ev": EV_REPORT, "id": "a1", "task": "x"},
        ]
        self.assertIsNone(self._limit(evs))

    def test_no_kind_field_over_limit_asks_main(self):
        self.assertEqual((self._limit([]) or {}).get("action"), "ask_main")

    def test_no_kind_field_fix_plan_task_lifts_the_limit(self):
        self.assertIsNone(self._limit([{"ev": EV_REPORT, "id": "a1", "task": FIX_PLAN + "-1"}]))


class AuditReportNameTest(unittest.TestCase):
    def test_audit_step_gives_report_name(self):
        self.assertEqual(audit_report_name("audit-arch-opus"), "audit-arch.md")

    def test_non_audit_steps_give_none(self):
        for task in ("merge-b1", "fix-plan-2", "task-3", "", None):
            with self.subTest(task=task):
                self.assertIsNone(audit_report_name(task))


if __name__ == "__main__":
    unittest.main()
