"""A stage that is in the middle of its run when the tools are installed: its log, cards and project file hold what the older version wrote, and it goes on."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import webskip
from pipeline.metrics import session_totals
from pipeline.steps_fields import fix_round_fields
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import ANSWERS_FAULT, FAULT, FixRoundDrive, report

OLD_SETTINGS = {"fix_class_check": True, "entry_probe": True, "entry_session": True, "entry_pairs_examiner": True, "examiner_unchecked_blocks": True}
CARD = "Status: research\n\n## Scenarios\n- a cut after row 2: rows 1 and 2 stay\n\n## Spec findings\n- store.py: drop row 2\n"
PAIRS = "audit-exam-pairs"  # the step of the removed examiner of entry pairs


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class OldEventsTest(FixRoundDrive, unittest.TestCase):
    def setUp(self):
        super().setUp()
        err = contextlib.redirect_stderr(io.StringIO())  # the lines on the removed settings
        err.__enter__()
        self.addCleanup(err.__exit__, None, None, None)
        self.setting(**OLD_SETTINGS)
        card = Path(self.d, ".work/s/cards/L7.md")
        card.parent.mkdir()
        card.write_text(CARD, encoding="utf-8")
        self.log = Path(self.d, ".work/s/orch.jsonl")

    def events(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def append(self, *events):
        with self.log.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(e) + "\n" for e in events)

    def failed_round(self, *old):
        """Runs up to the open fix plan of a failed L7, with the OLD events in the log. -> the dispatch of the plan, marked as the older version did."""
        self.finish_audits(self.to_audits(), report("partly met", FAULT, word="FIXES"))
        self.append(*old)
        plan = self.batch()[0]
        evs = self.events()
        for e in evs:
            if e["ev"] == "dispatch" and e["id"] == plan["id"]:
                e["class_asked"] = True
        self.log.write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")
        return plan

    def test_a_fix_plan_that_was_asked_for_the_old_headers_needs_none(self):
        for head in ("", "Fault-class: a cut run drops its open row\nOther-sites: tools/c.py main; see grep notes\n"):
            with self.subTest(head):
                plan = self.failed_round()
                self.assertNotIn("a cut after row 2: rows 1 and 2 stay", plan["prompt"])
                self.add_task("task-3", "L7: keep the rows", ANSWERS_FAULT + head)
                self.answer(plan, "VERDICT: DONE")
                order, message = self.drive()
                self.assertEqual(order[0], "task-3", message)
                self.assertIn("audit-exam-L7-2", order)
            self.doCleanups()
            self.setUp()

    def test_a_retry_that_carries_an_old_header_problem_runs_the_plan_again(self):
        plan = self.failed_round()
        self.add_task("task-3", "L7: keep the rows", ANSWERS_FAULT)
        self.answer(plan, "VERDICT: DONE")
        self.append({"ev": "retry", "task": "fix-plan-1", "note": "fix-class: task-3: no `Fault-class:` header line", "plan_check": ["fix-class: task-3: x"]})
        order, message = self.drive()
        self.assertEqual(order[0], "fix-plan-1", message)
        self.assertIn("task-3", order)

    def test_a_finished_pairs_step_is_no_entry_and_stops_nothing(self):
        old = [
            {"ev": "dispatch", "id": "p1", "task": PAIRS, "role": "examiner", "agent": "examiner", "model": "sonnet"},
            {"ev": "report", "id": "p1", "task": PAIRS, "role": "examiner", "verdict": "NOT-CHECKED", "reason": "x", "unchecked": ["L7+L8: no compiler"]},
        ]
        plan = self.failed_round(*old)
        self.add_task("task-3", "L7: keep the rows", ANSWERS_FAULT)
        self.answer(plan, "VERDICT: DONE")
        order, message = self.drive()
        self.assertEqual(order[0], "task-3", message)
        self.assertNotIn(PAIRS, order)
        self.assertIn(f"NOT CHECKED: {PAIRS}: L7+L8: no compiler", webskip.skips(self.d, "s"))

    def test_an_open_pairs_dispatch_does_not_stop_the_stage(self):
        steps = self.to_audits()
        self.append({"ev": "dispatch", "id": "p1", "task": PAIRS, "role": "examiner", "agent": "examiner", "model": "sonnet"})
        got = self.answer({"id": "p1", "agent": "examiner"}, report("met", pairs=["L7+L8: total after a cut: 3"]))
        self.assertEqual(got["verdict"], "CLEAN", got)
        self.finish_audits(steps, report("met"))
        order, message = self.drive()
        self.assertNotIn("fix-plan-1", order, message)

    def test_old_metrics_lines_are_read_and_a_new_dispatch_has_no_old_field(self):
        path = Path(self.d, ".work/s/metrics.jsonl")
        session = {"ev": "session", "id": "a1", "agent": "dev", "model": "haiku", "sid": "sid1", "cost_usd": 0.5, "verdict": "DONE", "resumed": True}
        rows = ({"ev": "probe", "entry": "L7", "card": True, "seams": 1, "research": True}, session, {**session, "id": "probe-L7", "agent": "examiner"})
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertEqual(session_totals(path), (2, 1.0))
        d = {"id": "a2", "role": "architect", "task": "fix-plan-1", "prompt": "Fault-class:"}
        self.assertEqual(sorted(fix_round_fields(str(path.parent), [], d)), ["known", "plan"])


if __name__ == "__main__":
    unittest.main()
