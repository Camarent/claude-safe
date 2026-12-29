"""The reviewer, gate, job-check and scope scans pair events by report id through event_links: a dispatch's answers field decides
when it is present; without it the position reading decides, as before."""

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import (
    CAUSE_ESCALATION_GATE,
    CAUSE_JOB_CHECK,
    CAUSE_SCOPE,
    DEV,
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_ANSWERS_KEY,
    EVENT_CAUSE_KEY,
    FAIL,
    JOB_CHECK_CMD_KEY,
    PASS,
    REVIEWER,
)
from pipeline.steps import _reviewer_before, _script_followup
from pipeline.steps_gate import _gate_after_failure
from pipeline.steps_review import _job_check_script, _scope_script

TASK = {"id": "t1"}


def _disp(i, role, answers=None, cause=None, task="t1"):
    """A dispatch event; `answers` is set only when given (None leaves the key absent)."""
    e = {"ev": EV_DISPATCH, "id": i, "task": task, "role": role}
    if answers is not None:
        e[EVENT_ANSWERS_KEY] = answers
    if cause is not None:
        e[EVENT_CAUSE_KEY] = cause
    return e


def _rep(i, role, verdict, task="t1"):
    return {"ev": EV_REPORT, "id": i, "task": task, "role": role, "verdict": verdict, "file": f"{i}.md"}


def _a(log):
    """The job namespace whose whole event log is `log`."""
    return types.SimpleNamespace(stage="s", dir=".", orch_events=log)


class ReviewerScanByKey(unittest.TestCase):
    def test_key_picks_fail_the_position_reading_misses(self):
        # position reads the nearest reviewer report rx (PASS); the dev dispatch's key reads the FAIL rv1
        log = [_rep("rv1", REVIEWER, FAIL), _rep("rx", REVIEWER, PASS), _disp("dv2", DEV, answers="rv1"), _rep("dv2", DEV, DONE)]
        self.assertEqual(_reviewer_before(_a(log), log, log[3])["id"], "rv1")

    def test_without_key_position_decides(self):
        # no key: the nearest reviewer report before the dev DONE is the FAIL rv1, as in the old position reading
        log = [_rep("rv1", REVIEWER, FAIL), _disp("dv2", DEV), _rep("dv2", DEV, DONE)]
        self.assertEqual(_reviewer_before(_a(log), log, log[2])["id"], "rv1")

    def test_retry_with_empty_key_gives_none(self):
        # a retry dispatch reacts to no report (answers ""): the earlier FAIL is not its rework, so no reviewer report
        log = [_rep("rv1", REVIEWER, FAIL), _disp("dv2", DEV, answers=""), _rep("dv2", DEV, DONE)]
        self.assertIsNone(_reviewer_before(_a(log), log, log[2]))


class GateScanByKey(unittest.TestCase):
    def setUp(self):
        self.veto = mock.patch("pipeline.steps_gate._gate_veto", return_value="VETO").start()
        self.script = mock.patch("pipeline.steps_gate._gate_script", return_value="SCRIPT").start()
        self.addCleanup(mock.patch.stopall)

    def test_gate_dispatched_before_failure_found_by_key(self):
        # the gate's key names the failure x, but the gate stands before x in the log: position alone would dispatch a second gate
        fail = _rep("x", DEV, FAIL)
        log = [_disp("g1", REVIEWER, answers="x", cause=CAUSE_ESCALATION_GATE), _rep("g1", REVIEWER, FAIL), fail]
        self.assertEqual(_gate_after_failure(_a(log), TASK, log, "rid", fail, "R"), "VETO")
        self.script.assert_not_called()

    def test_gate_reached_through_later_report_found_no_second_dispatch(self):
        # the gate answers y, and y answers the failure x: the chain reaches x through a later report
        fail = _rep("x", DEV, FAIL)
        log = [
            fail,
            _disp("y", DEV, answers="x"),
            _rep("y", DEV, DONE),
            _disp("g1", REVIEWER, answers="y", cause=CAUSE_ESCALATION_GATE),
            _rep("g1", REVIEWER, FAIL),
        ]
        self.assertEqual(_gate_after_failure(_a(log), TASK, log, "rid", fail, "R"), "VETO")
        self.script.assert_not_called()

    def test_gate_without_key_found_by_position(self):
        fail = _rep("x", DEV, FAIL)
        log = [fail, _disp("g1", REVIEWER, cause=CAUSE_ESCALATION_GATE), _rep("g1", REVIEWER, FAIL)]
        self.assertEqual(_gate_after_failure(_a(log), TASK, log, "rid", fail, "R"), "VETO")
        self.script.assert_not_called()


class PassedGatePlansTheStepAgain(unittest.TestCase):
    def test_passed_gate_is_not_dispatched_again_and_all_gate_events_are_dropped_at_once(self):
        # the step is planned again without the gate events: the gate must still be found in the whole log, and dropping
        # one gate per recursion level ran into the recursion limit on a long log
        fail = _rep("x", DEV, FAIL)
        # the gates answer a later report whose chain ends short of the failure (a retry report with no dispatch)
        log = [fail, _rep("retry-1", DEV, DONE)]
        for i in ("g1", "g2"):
            log += [_disp(i, "script", answers="retry-1", cause=CAUSE_ESCALATION_GATE), _rep(i, "script", DONE)]
        a = _a(log)
        with (
            mock.patch("pipeline.steps._next_step", return_value="NEXT") as again,
            mock.patch("pipeline.steps_gate._gate_script", return_value="SCRIPT"),
        ):
            self.assertEqual(_script_followup(a, TASK, log, "rid", None, log[-1]), "NEXT")
            planned = again.call_args.args[2]
            self.assertEqual(planned, log[:2])
            self.assertEqual(_gate_after_failure(a, TASK, planned, "rid", fail, "R"), "R")


class ScriptScansByKey(unittest.TestCase):
    def setUp(self):
        self.project = mock.patch("pipeline.steps_review.project", return_value={JOB_CHECK_CMD_KEY: "make check"}).start()
        self.job_info = mock.patch("pipeline.steps_review.job_info", return_value={"root": "/wt"}).start()
        self.tool_cmd = mock.patch("pipeline.steps_review.tool_cmd", return_value="tool").start()
        self.addCleanup(mock.patch.stopall)

    def test_job_check_key_on_last_dev_done_skips_it(self):
        # the job check's key names dv2, the last dev DONE; it stands before dv2, so position would run it again
        log = [_disp("j1", "script", answers="dv2", cause=CAUSE_JOB_CHECK), _rep("dv2", DEV, DONE)]
        self.assertIsNone(_job_check_script(_a(log), TASK, log, "rid"))

    def test_job_check_without_key_position_skips_after_done(self):
        log = [_rep("dv2", DEV, DONE), _disp("j1", "script", cause=CAUSE_JOB_CHECK), _rep("j1", "script", PASS)]
        self.assertIsNone(_job_check_script(_a(log), TASK, log, "rid"))

    def test_job_check_retry_key_on_earlier_done_runs_again(self):
        # the key names dv1, an earlier dev DONE: the check did not run for the new dv2, so it runs again
        log = [_rep("dv1", DEV, DONE), _disp("j1", "script", answers="dv1", cause=CAUSE_JOB_CHECK), _rep("dv2", DEV, DONE)]
        self.assertIsNotNone(_job_check_script(_a(log), TASK, log, "rid"))

    def test_scope_key_on_last_dev_done_skips_it(self):
        log = [_disp("s1", "script", answers="dv2", cause=CAUSE_SCOPE), _rep("dv2", DEV, DONE)]
        self.assertIsNone(_scope_script(_a(log), TASK, log, "rid"))

    def test_scope_without_key_position_skips_after_done(self):
        log = [_rep("dv2", DEV, DONE), _disp("s1", "script", cause=CAUSE_SCOPE)]
        self.assertIsNone(_scope_script(_a(log), TASK, log, "rid"))

    def test_scope_retry_key_on_earlier_done_runs_again(self):
        log = [_rep("dv1", DEV, DONE), _disp("s1", "script", answers="dv1", cause=CAUSE_SCOPE), _rep("dv2", DEV, DONE)]
        self.assertIsNotNone(_scope_script(_a(log), TASK, log, "rid"))


if __name__ == "__main__":
    unittest.main()
