"""A fix-plan round answers for its own tasks: an older fix task does not count against it, an old round is not held to a new rule, and a plan that fails
its check is written again before anybody builds it."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fix_round
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, EntryStage, report

HEADERS = "Fault-class: a cut run drops its open row\nOther-sites: none - grep save over tools\n"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class FixRoundStageTest(EntryStage, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.setting(fix_class_check=True)  # off by default
        self.plans = {}

    def add_task(self, tid, title, head):
        tasks = Path(self.d, ".work/s/TASKS.md")
        text = tasks.read_text(encoding="utf-8")
        if f"- {tid} " not in text:
            tasks.write_text(text.replace("\n\nGraph:", f"\n- {tid} {title} - review: task\n\nGraph:"), encoding="utf-8")
        Path(self.d, f".work/s/{tid}.md").write_text(f"# {tid}: {title}\n{head}\nTest: x\nDone: y\n", encoding="utf-8")

    def plain_answer(self, d):
        agent = d["agent"]
        if agent == "examiner":
            return report("met")
        return f"VERDICT: {'PASS' if agent in ('tester', 'reviewer') else 'CLEAN' if 'audit' in agent else 'DONE'}"

    def drive(self, answers=None):
        """Run the stage on; PLANS holds the task each run of a fix-plan step writes. -> the steps in order, then the last decision."""
        order: list[str] = []
        for _ in range(60):
            r = self.go("next")
            if r["action"] != "dispatch":
                return [*order, r["action"]], r.get("message", "")
            for d in r["dispatches"]:
                step = self.step_of(d)
                order.append(step)
                if self.plans.get(step):
                    self.add_task(*self.plans[step].pop(0))
                queue = (answers or {}).get(step)
                self.answer(d, queue.pop(0) if queue else self.plain_answer(d))
        raise AssertionError(f"no end: {order}")

    def test_an_older_fix_task_of_another_entry_does_not_block_the_plan(self):
        self.add_task("task-2", "L8: red test", "Origin: fix-plan\n" + HEADERS)
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", HEADERS)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertLess(order.index("task-3"), order.index("audit-exam-L7-2"))

    def test_a_plan_without_the_headers_is_written_again_before_its_task_is_built(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ""), ("task-3", "L7: keep the rows", HEADERS)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        first = order.index("fix-plan-1")
        self.assertEqual(order[first : first + 3], ["fix-plan-1", "fix-plan-1", "task-3"], message)
        self.assertIn("audit-exam-L7-2", order)

    def test_a_plan_that_still_fails_asks_the_lead_and_builds_nothing(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ""), ("task-3", "L7: keep all rows", "")]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)
        self.assertIn("skip --step", message)
        self.go("skip", "--step", "fix-plan-1")
        self.assertIn("task-3", self.drive()[0])

    def test_a_blocked_second_plan_still_holds_its_task(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", "")]}
        faults = {"audit-exam-L7": [report("partly met", FAULT, word="FIXES")], "fix-plan-1": ["VERDICT: DONE", "VERDICT: BLOCKED\nno repo here"]}
        order, _ = self.drive(faults)
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)

    def test_a_round_whose_brief_did_not_ask_for_the_headers_passes(self):
        self.setting(fix_class_check=False)
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", "")]}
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
