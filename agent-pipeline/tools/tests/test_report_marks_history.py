"""The E1 and steps_history readers take PLAN-ERROR, SPEC-CONFLICT, EXACT-FIX and the missing-harness reason from the stored marks of a report event.

A report file with no marker line proves the stored marks decide. An event without the marks field keeps the text reading. A replan, a retry and
interleaved waves never change the result of a stored report."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import e1, report_marks, steps_history
from pipeline.configuration import EV_DISPATCH, EV_REPORT, EV_RETRY, FAIL, MODEL_HAIKU, PASS
from pipeline.configuration.verdicts import (
    EVENT_MARKS_KEY,
    MARK_ESCALATE_REASON,
    MARK_EXACT_FIX,
    MARK_PLAN_ERROR,
    MARK_SPEC_CONFLICT,
)

PLAIN_FAIL = "VERDICT: FAIL\nwrong 1, risky 0, nit 0\n"  # a report text with no marker line


class StoredMarksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name

    def write(self, name, text):
        p = Path(self.d, name)
        p.write_text(text, encoding="utf-8")
        return str(p)

    def event(self, name, verdict, text, marks=None, role="reviewer", sid="r1"):
        ev = {"ev": EV_REPORT, "id": sid, "task": "t1", "role": role, "verdict": verdict, "file": self.write(name, text)}
        if marks is not None:
            ev[EVENT_MARKS_KEY] = marks
        return ev

    def test_plan_error_comes_from_stored_marks(self):
        e = self.event("r1.md", FAIL, PLAIN_FAIL, marks={MARK_PLAN_ERROR: "fix the Done line"})
        self.assertEqual(steps_history._plan_error(e), "fix the Done line")

    def test_spec_conflict_comes_from_stored_marks(self):
        e = self.event("r1.md", FAIL, PLAIN_FAIL, marks={MARK_SPEC_CONFLICT: "the Done line bans a partial merge"})
        self.assertEqual(steps_history._spec_conflict(e), "the Done line bans a partial merge")

    def test_stored_marks_still_need_a_reviewer_fail(self):
        e = self.event("r1.md", PASS, PLAIN_FAIL, marks={MARK_PLAN_ERROR: "fix the Done line"})
        self.assertIsNone(steps_history._plan_error(e))

    def test_exact_fix_comes_from_stored_marks(self):
        e = self.event("r1.md", FAIL, PLAIN_FAIL, marks={MARK_EXACT_FIX: True})
        self.assertTrue(e1.is_exact_fix(e))

    def test_missing_harness_comes_from_stored_marks(self):
        e = self.event("d1.md", "ESCALATE", "VERDICT: ESCALATE\n", marks={MARK_ESCALATE_REASON: "the fixture is missing"}, role="dev")
        self.assertEqual(e1.missing_harness_escalate(e), "the fixture is missing")
        self.assertTrue(e1.is_missing_harness(e))

    def test_full_stored_marks_do_not_open_the_report_file(self):
        full = report_marks.text_marks(PLAIN_FAIL)
        full[MARK_PLAN_ERROR] = "fix the Done line"
        e = self.event("r1.md", FAIL, PLAIN_FAIL, marks=full)
        with mock.patch.object(report_marks, "_report_text", side_effect=AssertionError("report file read")):
            self.assertEqual(report_marks.marks(e)[MARK_PLAN_ERROR], "fix the Done line")

    def test_events_without_marks_keep_the_text_reading(self):
        plan = self.event("r1.md", FAIL, "VERDICT: FAIL\nPLAN-ERROR: fix the Done line\n")
        spec = self.event("r2.md", FAIL, "VERDICT: FAIL\nSPEC-CONFLICT: the Done line bans a partial merge\n", sid="r2")
        fix = self.event("r3.md", FAIL, "VERDICT: FAIL\nEXACT-FIX: a.py:3 drop the import\n", sid="r3")
        harness = self.event("d1.md", "ESCALATE", "VERDICT: ESCALATE\nReason: the fixture is missing\n", role="dev", sid="d1")
        self.assertEqual(steps_history._plan_error(plan), "fix the Done line")
        self.assertEqual(steps_history._spec_conflict(spec), "the Done line bans a partial merge")
        self.assertTrue(e1.is_exact_fix(fix))
        self.assertTrue(e1.is_missing_harness(harness))

    def test_replan_rewrites_do_not_change_the_stored_result(self):
        phase = Path(self.d, "phase")
        phase.mkdir()
        (phase / "TASKS.md").write_text("task-1 Done: old\n", encoding="utf-8")
        (phase / "task-1.md").write_text("Done: old\n", encoding="utf-8")
        e = self.event("r1.md", FAIL, PLAIN_FAIL, marks={MARK_PLAN_ERROR: "fix the Done line"})
        before = steps_history._plan_error(e)
        (phase / "TASKS.md").write_text("task-1 Done: rewritten after the report\n", encoding="utf-8")
        (phase / "task-1.md").write_text("Done: rewritten after the report\n", encoding="utf-8")
        self.assertEqual(steps_history._plan_error(e), before)
        self.assertEqual(before, "fix the Done line")

    def test_retry_keeps_only_the_new_report_and_its_marks(self):
        old = self.event("r1.md", FAIL, PLAIN_FAIL, marks={MARK_PLAN_ERROR: "first detail"})
        retry = {"ev": EV_RETRY, "task": "t1", "id": "retry"}
        new = self.event("r2.md", FAIL, PLAIN_FAIL, marks={MARK_PLAN_ERROR: "second detail"}, sid="r2")
        hist = steps_history.history([old, retry, new], "t1")
        self.assertEqual(hist, [new])
        self.assertEqual(steps_history._plan_error(hist[-1]), "second detail")
        self.assertEqual(e1._failed_review_rounds(hist), 0)

    def test_waves_reordered_give_the_same_result_per_task(self):
        dev = {"ev": EV_DISPATCH, "id": "d1", "task": "t1", "role": "dev", "model": MODEL_HAIKU, "why": None}
        t1_fail = self.event("t1.md", FAIL, PLAIN_FAIL, marks={MARK_PLAN_ERROR: "t1 detail"}, sid="r1")
        t2_fail = self.event("t2.md", FAIL, PLAIN_FAIL, sid="r2")
        t2_fail["task"] = "t2"
        t1_fail["wave"], t2_fail["wave"] = 2, 1
        alone = e1._failed_review_rounds(steps_history.history([dev, t1_fail], "t1"))
        interleaved = [t2_fail, dev, t1_fail]
        self.assertEqual(e1._failed_review_rounds(steps_history.history(interleaved, "t1")), alone)
        self.assertEqual(steps_history._plan_error(steps_history.history(interleaved, "t1")[-1]), "t1 detail")


if __name__ == "__main__":
    unittest.main()
