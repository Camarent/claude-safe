"""The history readers take a dispatch's cause and extra-round flag from the event's fields, or from the old `why` text when a field is absent."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps, steps_review
from pipeline.configuration import BLOCKED, CAUSE_TEST_RUN, DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, EXTRA_ROUND_WHY, FAIL, TEST_RUN_WHY
from pipeline.configuration.event_causes import CODE_CHECK_ERROR, CODE_OTHER
from pipeline.configuration.step_texts import CHECK_ERROR_REASON
from pipeline.steps_history import TaskState, extra_rounds_ran, history


def _disp(rid, why=None, cause=None, extra=None, task="t1"):
    e = {"ev": EV_DISPATCH, "id": rid, "task": task, "role": "script", "why": why}
    if cause is not None:
        e["cause"] = cause
    if extra is not None:
        e["extra_round"] = extra
    return e


def _fail(rid, task="t1"):
    return {"ev": EV_REPORT, "id": rid, "task": task, "role": "script", "verdict": FAIL, "file": "", "reason": ""}


def _retry(task="t1"):
    return {"ev": EV_RETRY, "task": task}


def _report(verdict, reason, reason_code=None):
    e = {"ev": EV_REPORT, "id": "r1", "task": "t1", "role": "reviewer", "verdict": verdict, "file": "", "reason": reason}
    if reason_code is not None:
        e["reason_code"] = reason_code
    return e


class ExtraRoundsTest(unittest.TestCase):
    def test_extra_round_from_field_when_why_reworded(self):
        self.assertEqual(extra_rounds_ran([_disp("d1", why="dev rework", extra=True)]), 1)

    def test_extra_round_field_false_wins_over_marker_in_why(self):
        self.assertEqual(extra_rounds_ran([_disp("d1", why=f"dev rework; {EXTRA_ROUND_WHY}", extra=False)]), 0)

    def test_extra_round_from_old_why_when_field_absent(self):
        self.assertEqual(extra_rounds_ran([_disp("d1", why=f"dev rework; {EXTRA_ROUND_WHY}")]), 1)

    def test_retry_resets_extra_rounds_of_the_task(self):
        evs = [_disp("d1", why="dev rework", extra=True), _retry(), _disp("d2", why="dev rework", extra=False)]
        self.assertEqual(extra_rounds_ran(history(evs, "t1")), 0)

    def test_other_tasks_extra_rounds_do_not_count_in_a_reordered_wave(self):
        evs = [_disp("o1", why="dev rework", extra=True, task="t2"), _disp("d1", why="dev rework", extra=True), _disp("o2", why="x", extra=True, task="t2")]
        self.assertEqual(extra_rounds_ran(history(evs, "t1")), 1)


class ReplanTest(unittest.TestCase):
    def test_replanned_task_reads_field_not_reworded_why(self):
        before = [_disp("d1", why="dev rework", extra=True), _disp("s1", why="checks", cause=CAUSE_TEST_RUN), _fail("s1")]
        after = [_disp("d1", why=f"dev rework; {EXTRA_ROUND_WHY}", extra=False), _disp("s1", why="checks", cause=CAUSE_TEST_RUN)]
        self.assertEqual(extra_rounds_ran(history(before, "t1")), 1)
        mine = history([*before, _retry(), *after], "t1")
        self.assertEqual(extra_rounds_ran(mine), 0)
        state = TaskState(None, {"id": "t1"}, mine)
        self.assertEqual(state.test_ids, {"s1"})
        self.assertEqual(state.test_fails, 0)


class TestRunIdsTest(unittest.TestCase):
    def test_test_run_ids_from_cause_field_when_why_reworded(self):
        mine = [_disp("s1", why="checks", cause=CAUSE_TEST_RUN)]
        self.assertEqual(TaskState(None, {"id": "t1"}, mine).test_ids, {"s1"})

    def test_test_run_ids_from_old_why_when_field_absent(self):
        mine = [_disp("s1", why=f"{TEST_RUN_WHY} (the task's Test lines)")]
        self.assertEqual(TaskState(None, {"id": "t1"}, mine).test_ids, {"s1"})

    def test_test_run_red_counts_from_field_when_why_reworded(self):
        mine = [_disp("s1", why="checks", cause=CAUSE_TEST_RUN), _fail("s1")]
        self.assertEqual(TaskState(None, {"id": "t1"}, mine).test_fails, 1)

    def test_reordered_wave_keeps_only_own_task_test_runs(self):
        mine = [
            _disp("o1", why="checks", cause=CAUSE_TEST_RUN, task="t2"),
            _disp("s1", why="checks", cause=CAUSE_TEST_RUN),
            _fail("o1", task="t2"),
        ]
        state = TaskState(None, {"id": "t1"}, history(mine, "t1"))
        self.assertEqual(state.test_ids, {"s1"})
        self.assertEqual(state.test_fails, 0)


class CheckErrorReviewTest(unittest.TestCase):
    def _action(self, last):
        a = SimpleNamespace(stage="s", dir=".")
        dev = {"action": "dispatch", "agent": "dev"}
        deps = steps_review.ReviewerDeps(lambda *_args, **_kw: dev, 0, lambda *_args, **_kw: None)
        return steps_review.after_reviewer(a, {"id": "t1"}, [last], "a9", SimpleNamespace(rounds=1), last, deps)

    def test_check_error_from_field_when_reason_reworded(self):
        act = self._action(_report(FAIL, "reworded text", CODE_CHECK_ERROR))
        self.assertEqual(act["action"], "ask_main")
        self.assertIn("CHECK-ERROR again", act["message"])

    def test_check_error_from_old_reason_when_field_absent(self):
        act = self._action(_report(FAIL, CHECK_ERROR_REASON))
        self.assertIn("CHECK-ERROR again", act["message"])

    def test_field_other_wins_over_check_error_reason(self):
        self.assertEqual(self._action(_report(FAIL, CHECK_ERROR_REASON, CODE_OTHER))["agent"], "dev")


class UnclearBlockedEvidenceTest(unittest.TestCase):
    def _green(self, last):
        with mock.patch.object(steps, "job_diff", return_value="diff"), mock.patch.object(steps, "_test_run", return_value=(DONE, "ok")):
            return steps._evidence_green(None, {"id": "t1"}, last)

    def test_unclear_from_field_when_reason_reworded(self):
        self.assertTrue(self._green(_report(BLOCKED, "reworded text", CODE_CHECK_ERROR)))

    def test_unclear_from_old_reason_when_field_absent(self):
        self.assertTrue(self._green(_report(BLOCKED, CHECK_ERROR_REASON)))

    def test_field_other_wins_over_unclear_reason(self):
        self.assertFalse(self._green(_report(BLOCKED, CHECK_ERROR_REASON, CODE_OTHER)))


if __name__ == "__main__":
    unittest.main()
