"""A fix plan that leaves a finding out is written again by a bounded ladder (the routed model, then Opus, then the lead)
and is never judged again once the cleanup deleted its task files."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import CLEANUP_STEP, MODEL_OPUS
from pipeline.providers import route_of
from pipeline.util import append_event, read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FixRoundDrive, audit_report, fixed

LONG = "a lower question is opened on the canonical concept " + "and the merge is undone " * 30 + "END-OF-TEXT"
S7 = ("S7", "wrong", LONG)
S1 = ("S1", "wrong", "evidence replaces the source")


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class FixPlanRetryTest(FixRoundDrive, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.briefs: dict[str, list[dict]] = {}

    def plain_answer(self, d):
        step = self.step_of(d)
        if step == CLEANUP_STEP:  # what the real step does: the task files of the finished stage go, TASKS.md stays
            for path in Path(self.d, ".work/s").glob("task-*.md"):
                path.unlink()
        return super().plain_answer(d)

    def go(self, *args):
        r = super().go(*args)
        for d in r.get("dispatches", []) if args[0] == "next" else []:
            self.briefs.setdefault(self.step_of(d), []).append(d)
        return r

    def events(self, **match):
        return [e for e in read_jsonl(f"{self.d}/.work/s/orch.jsonl") if all(e.get(key) == value for key, value in match.items())]

    def models(self, step="fix-plan-1"):
        return [e["model"] for e in self.events(ev="dispatch", task=step)]

    def test_a_finished_stage_is_not_asked_for_answers_its_cleanup_deleted(self):
        """The stop of a real run: the second plan answered every finding, its tasks landed, the re-audits were CLEAN, and the check then read no file."""
        self.plans = {"fix-plan-1": [("task-3", "first", "Answers: audit-sec/S1")], "fix-plan-2": [("task-4", "second", "Answers: audit-sec/S7")]}
        again = audit_report("FIXES", S7, earlier=fixed([{"id": "S1"}]))
        order, message = self.drive({"audit-sec": [audit_report("FIXES", S1)], "audit-sec-2": [again]})
        while order[-1] == "ask_main" and "master-merged" in message:  # the one step of this flow a person does
            self.go("skip", "--step", "master-merged")
            more, message = self.drive()
            order = order[:-1] + more
        self.assertIn(CLEANUP_STEP, order, message)
        self.assertEqual((order[-1], self.events(ev="ask", task="fix-plan-2")), ("done", []), message)
        self.assertNotIn("fix-cover:", json.dumps(self.events(ev="ask")))
        self.assertEqual((order.count("fix-plan-1"), order.count("fix-plan-2")), (1, 1))

    def test_a_third_run_is_opus_and_ends_without_the_lead(self):
        self.plans = {"fix-plan-1": [[], ("task-3", "one", "Answers: audit-sec/S1"), ("task-4", "two", "Answers: audit-sec/S7")]}
        order, message = self.drive({"audit-sec": [audit_report("FIXES", S7, S1)]})
        self.assertEqual(self.models(), [None, None, MODEL_OPUS], message)
        self.assertIn("audit-sec-2", order)
        self.assertNotIn("fix-cover:", message)
        last = self.events(ev="dispatch", task="fix-plan-1")[-1]
        self.assertTrue(last["why"].startswith("route: "), last["why"])
        self.assertEqual(route_of(last), (None, None))  # Opus never goes to the routed provider
        self.assertEqual(route_of({**last, "model": None}), ("fix-plan", None))

    def test_the_next_run_starts_with_the_whole_text_of_what_is_missing(self):
        self.plans = {"fix-plan-1": [("task-3", "one", "Answers: audit-sec/S1"), ("task-4", "two", "Answers: audit-sec/S7")]}
        self.drive({"audit-sec": [audit_report("FIXES", S1, S7, ("S9", "wrong", "third " * 120 + "THIRD-END"))]})
        second = self.briefs["fix-plan-1"][1]["prompt"]
        front = second[: second.index("Stage s:")]
        self.assertTrue(front.startswith("Start check (read first)"), front[:80])
        for text in ("audit-sec/S7", "END-OF-TEXT", "audit-sec/S9", "THIRD-END", "audits/audit-sec.md"):
            self.assertIn(text, front)
        self.assertNotIn("audit-sec/S1`", front)

    def test_the_retry_of_a_restarted_driver_hides_nothing_and_resets_no_count(self):
        steps = self.to_audits()
        for step, d in steps.items():
            self.answer(d, audit_report("FIXES", S7) if step == "audit-sec" else self.plain_answer(d))
        self.answer(self.batch()[0], "VERDICT: DONE")
        log = f"{self.d}/.work/s/orch.jsonl"
        append_event(log, {"ev": "retry", "task": "fix-plan-1", "role": "architect", "note": "never reported: runs again", "stale": True})
        (second,) = self.batch()
        self.assertIn("END-OF-TEXT", second["prompt"])
        self.answer(second, "VERDICT: DONE")
        (third,) = self.batch()
        self.assertEqual(third["model"], MODEL_OPUS)

    def test_a_reset_by_the_lead_starts_the_ladder_again(self):
        order, _ = self.drive({"audit-sec": [audit_report("FIXES", S7)]})
        self.assertEqual((order.count("fix-plan-1"), order[-1]), (3, "ask_main"))
        self.go("retry", "--step", "fix-plan-1", "--note", "edit a.py:3 plan S7")
        order, _ = self.drive()
        self.assertEqual((order.count("fix-plan-1"), order[-1]), (3, "ask_main"))
        self.assertEqual(self.models(), [None, None, MODEL_OPUS] * 2)


if __name__ == "__main__":
    unittest.main()
