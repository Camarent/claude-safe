"""A fix-plan round answers for its own tasks: an older fix task does not count against it, an old round is not held to a new rule, and a plan that fails
its check is written again before anybody builds it."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fix_round
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import ANSWERS_FAULT, FAULT, FixRoundDrive, report

HEADERS = "Fault-class: a cut run drops its open row\nOther-sites: none - grep save over tools\n"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class FixRoundStageTest(FixRoundDrive, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.setting(fix_class_check=True)  # off by default

    def test_an_older_fix_task_of_another_entry_does_not_block_the_plan(self):
        self.add_task("task-2", "L8: red test", "Origin: fix-plan\n" + HEADERS)
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ANSWERS_FAULT + HEADERS)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertLess(order.index("task-3"), order.index("audit-exam-L7-2"))

    def test_a_plan_without_the_headers_is_written_again_before_its_task_is_built(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ANSWERS_FAULT), ("task-3", "L7: keep the rows", ANSWERS_FAULT + HEADERS)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        first = order.index("fix-plan-1")
        self.assertEqual(order[first : first + 3], ["fix-plan-1", "fix-plan-1", "task-3"], message)
        self.assertIn("audit-exam-L7-2", order)

    def test_a_plan_that_still_fails_asks_the_lead_and_builds_nothing(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ANSWERS_FAULT), ("task-3", "L7: keep all rows", ANSWERS_FAULT)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)
        self.assertIn("skip --step", message)
        self.go("skip", "--step", "fix-plan-1")
        self.assertIn("task-3", self.drive()[0])

    def test_a_blocked_second_plan_still_holds_its_task(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ANSWERS_FAULT)]}
        faults = {"audit-exam-L7": [report("partly met", FAULT, word="FIXES")], "fix-plan-1": ["VERDICT: DONE", "VERDICT: BLOCKED\nno repo here"]}
        order, _ = self.drive(faults)
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)

    def test_a_round_whose_brief_did_not_ask_for_the_headers_passes(self):
        self.setting(fix_class_check=False)
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ANSWERS_FAULT)]}
        steps = self.to_audits()
        self.finish_audits(steps, report("partly met", FAULT, word="FIXES"))
        plan = self.batch()[0]
        self.add_task(*self.plans["fix-plan-1"].pop(0))
        self.answer(plan, "VERDICT: DONE")
        self.setting(fix_class_check=True)
        order, message = self.drive()
        self.assertEqual(order[0], "task-3", message)


class RoundTasksTest(unittest.TestCase):
    def dispatch(self, step, *known):
        return {"ev": "dispatch", "id": f"a-{step}", "task": step, "known": list(known)}

    def test_a_round_has_the_tasks_added_before_the_next_other_round(self):
        evs = [self.dispatch("fix-plan-1", "task-1"), self.dispatch("fix-plan-test", "task-1", "task-2")]
        now = ["task-1", "task-2", "task-3"]
        self.assertEqual(fix_round.round_tasks(evs, "fix-plan-1", now), ["task-2"])
        self.assertEqual(fix_round.round_tasks(evs, "fix-plan-test", now), ["task-3"])

    def test_a_second_run_keeps_the_tasks_of_the_first(self):
        evs = [self.dispatch("fix-plan-1", "task-1"), self.dispatch("fix-plan-1", "task-1", "task-2")]
        self.assertEqual(fix_round.round_tasks(evs, "fix-plan-1", ["task-1", "task-2", "task-3"]), ["task-2", "task-3"])

    def test_a_round_without_a_record_has_none(self):
        self.assertEqual(fix_round.round_tasks([{"ev": "dispatch", "task": "fix-plan-1"}], "fix-plan-1", ["task-1"]), [])


if __name__ == "__main__":
    unittest.main()
