"""A fix-plan round answers for its own tasks: an older fix task does not count against it, and a plan that fails its check is written again before anybody builds it."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fix_round
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import ANSWERS_FAULT, FAULT, FixRoundDrive, report


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class FixRoundStageTest(FixRoundDrive, unittest.TestCase):
    def test_an_older_fix_task_of_another_entry_does_not_block_the_plan(self):
        self.add_task("task-2", "L8: red test", "Origin: fix-plan\n")
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ANSWERS_FAULT)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertLess(order.index("task-3"), order.index("audit-exam-L7-2"))

    def test_a_plan_that_leaves_out_the_failed_entry_is_written_again_before_its_task_is_built(self):
        self.plans = {"fix-plan-1": [("task-3", "L8: count again", ANSWERS_FAULT), ("task-3", "L7: keep the rows", ANSWERS_FAULT)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        first = order.index("fix-plan-1")
        self.assertEqual(order[first : first + 3], ["fix-plan-1", "fix-plan-1", "task-3"], message)
        self.assertIn("audit-exam-L7-2", order)

    def test_a_plan_that_still_fails_asks_the_lead_and_builds_nothing(self):
        self.plans = {"fix-plan-1": [("task-3", "L8: count again", ANSWERS_FAULT), ("task-3", "L8: count all rows", ANSWERS_FAULT)]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)
        self.assertIn("skip --step", message)
        self.go("skip", "--step", "fix-plan-1")
        self.assertIn("task-3", self.drive()[0])

    def test_a_blocked_second_plan_still_holds_its_task(self):
        self.plans = {"fix-plan-1": [("task-3", "L8: count again", ANSWERS_FAULT)]}
        faults = {"audit-exam-L7": [report("partly met", FAULT, word="FIXES")], "fix-plan-1": ["VERDICT: DONE", "VERDICT: BLOCKED\nno repo here"]}
        order, _ = self.drive(faults)
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)

    def test_the_dev_and_the_reviewer_of_a_fix_task_read_the_findings_it_answers(self):
        spec = {**FAULT, "id": "E2", "kind": "spec", "text": "store.py save: the task text keeps row 2, it must go"}
        other = {**FAULT, "id": "E3", "text": "report.py total: an empty run ends red"}
        nits = Path(self.d, ".work/s/nits/s-a9.json")
        first = ("task-3", "L7: keep the rows", "Answers: audit-exam-L7/E1, audit-exam-L7/E2, s-a9#0\n")
        self.plans = {"fix-plan-1": [[first, ("task-4", "L7: the empty run", "Answers: audit-exam-L7/E3\n")]]}
        prompts: dict[tuple[str, str], str] = {}
        plain = self.plain_answer

        def keep(d):
            prompts[self.step_of(d), d["agent"]] = d["prompt"]
            if d["agent"] == "architect":  # after the audits, which would have to answer it
                nits.parent.mkdir()
                nits.write_text(json.dumps([{"severity": "nit", "file": "a.py", "line": 3, "text": "a stale comment"}]), encoding="utf-8")
            return plain(d)

        with mock.patch.object(self, "plain_answer", keep):
            order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, spec, other, word="FIXES")]})
        self.assertIn("audit-exam-L7-2", order, message)
        for agent in ("dev", "reviewer"):
            with self.subTest(agent):
                mine, second = prompts["task-3", agent], prompts["task-4", agent]
                for text in (FAULT["text"], spec["text"], "a stale comment", "audits/"):
                    self.assertIn(text, mine)
                self.assertNotIn(other["text"], mine)
                self.assertIn(other["text"], second)
                self.assertNotIn(spec["text"], second)
                self.assertNotIn("Findings this task answers", prompts.get(("task-1", agent), ""))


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
