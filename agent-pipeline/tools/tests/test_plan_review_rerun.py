"""plan_review re-review: each fix round is followed by a new dispatch; the verdict and gaps come from the last review."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_review as pr  # import after the sys.path insert above

FAIL_REPORT = "GAP: phase 2 has no done-when\nGAP: task 3 has no test\nVERDICT: FAIL"
DONE_REPORT = "all fine\nVERDICT: DONE"


class ScriptedReviewer:
    """Fake dispatch returns the scripted reports in order (the last one repeats); fix records its calls."""

    def __init__(self, reports, fix_error=None, dispatch_error=None):
        self.reports = list(reports)
        self.fix_error = fix_error
        self.dispatch_error = dispatch_error
        self.dispatched = []
        self.fixed = []

    def dispatch(self, model, kind):
        self.dispatched.append((model, kind))
        if self.dispatch_error:
            raise self.dispatch_error
        return self.reports.pop(0) if len(self.reports) > 1 else self.reports[0]

    def fix(self, report_text):
        self.fixed.append(report_text)
        if self.fix_error:
            raise self.fix_error


class RereviewTest(unittest.TestCase):
    def test_fail_then_fix_closes_all_second_review_done_gives_done(self):
        rec = ScriptedReviewer([FAIL_REPORT, DONE_REPORT])
        with mock.patch.object(pr, "PLAN_REVIEW_ROUNDS", 1):
            res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.gaps, res.rounds), ("DONE", [], 1))
        self.assertEqual(rec.fixed, [FAIL_REPORT])
        self.assertEqual(len(rec.dispatched), 2)

    def test_fix_closes_none_second_review_fail_gives_fail_with_same_gaps(self):
        rec = ScriptedReviewer([FAIL_REPORT, FAIL_REPORT])
        with mock.patch.object(pr, "PLAN_REVIEW_ROUNDS", 1):
            res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.rounds), ("FAIL", 1))
        self.assertEqual(res.gaps, ["GAP: phase 2 has no done-when", "GAP: task 3 has no test"])
        self.assertEqual(len(rec.dispatched), 2)

    def test_gaps_come_from_last_review(self):
        second = "GAP: only this one is left\nVERDICT: FAIL"
        rec = ScriptedReviewer([FAIL_REPORT, second])
        with mock.patch.object(pr, "PLAN_REVIEW_ROUNDS", 1):
            res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual(res.verdict, "FAIL")
        self.assertEqual(res.gaps, ["GAP: only this one is left"])

    def test_two_rounds_fix_and_rereview_twice(self):
        rec = ScriptedReviewer([FAIL_REPORT, FAIL_REPORT, DONE_REPORT])
        with mock.patch.object(pr, "PLAN_REVIEW_ROUNDS", 2):
            res = pr.run_review(pr.KIND_PHASE, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.rounds), ("DONE", 2))
        self.assertEqual(len(rec.fixed), 2)
        self.assertEqual(len(rec.dispatched), 3)

    def test_rereview_on_cover_blocked_by_the_reviewer(self):
        rec = ScriptedReviewer(["GAP-TASKS: 2\nGAP: a\nVERDICT: FAIL", "GAP-TASKS: 2\nGAP: many\nVERDICT: BLOCKED"])
        res = pr.run_review(pr.KIND_COVER, rec.dispatch, rec.fix, n_tasks=20, limit=20)
        self.assertEqual(res.verdict, "BLOCKED")
        self.assertEqual(res.rounds, 1)

    def test_rereview_empty_verdict_returns_empty(self):
        rec = ScriptedReviewer([FAIL_REPORT, "garbage, no verdict"])
        with mock.patch.object(pr, "PLAN_REVIEW_ROUNDS", 2):
            res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.rounds), ("", 1))
        self.assertEqual(len(rec.fixed), 1)

    def test_rereview_dispatch_exception_gives_error(self):
        rec = ScriptedReviewer([FAIL_REPORT])
        real_dispatch = rec.dispatch
        calls = []

        def flaky(model, kind):
            calls.append(kind)
            if len(calls) > 1:
                raise RuntimeError("session died on re-review")
            return real_dispatch(model, kind)

        res = pr.run_review(pr.KIND_TASK, flaky, rec.fix)
        self.assertEqual(res.verdict, "ERROR")
        self.assertEqual(len(rec.fixed), 1)

    def test_first_dispatch_exception_still_error_without_fix(self):
        rec = ScriptedReviewer([FAIL_REPORT], dispatch_error=RuntimeError("down"))
        res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual(res.verdict, "ERROR")
        self.assertEqual(rec.fixed, [])

    def test_fix_exception_still_error(self):
        rec = ScriptedReviewer([FAIL_REPORT], fix_error=RuntimeError("fix died"))
        res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual(res.verdict, "ERROR")
        self.assertEqual(len(rec.dispatched), 1)
