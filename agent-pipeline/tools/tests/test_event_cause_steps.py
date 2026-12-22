"""The step readers that decide through the event cause: a dispatch with the `cause` field decides on it even when its `why` text was reworded;
without the field the old `why` text decides; a dispatch that is missing keeps the old default."""

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import (
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ESCALATION_GATE,
    CAUSE_RESEARCH_APPLY,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    DONE,
    ENV_REPAIR_MAX,
    ENV_REPAIR_WHY,
    ESCALATION_GATE_WHY,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_CAUSE_KEY,
    FAIL,
    PASS,
    RESEARCH_APPLY_WHY,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    WEB_TESTER,
)
from pipeline.steps_env import GATES_KIND, TEST_KIND, env_repair, env_repair_kind
from pipeline.steps_gate import _after_task_gates_red, _gate_after_failure
from pipeline.steps_phase import _next_webtest
from pipeline.steps_research import _next_research

TASK = {"id": "t1"}
REWORDED = "rewritten text, no cause word"
A = types.SimpleNamespace(stage="s", dir=".")


def _disp(rid, why=None, cause=None, role="script", task="t1"):
    e = {"ev": EV_DISPATCH, "id": rid, "task": task, "role": role, "why": why}
    if cause is not None:
        e[EVENT_CAUSE_KEY] = cause
    return e


def _rep(rid, verdict, role="script"):
    return {"ev": EV_REPORT, "id": rid, "task": "t1", "role": role, "verdict": verdict, "file": "f.md"}


class EnvRepairReaders(unittest.TestCase):
    def test_kind_from_cause_field_when_why_reworded(self):
        mine = [_disp("r1", REWORDED, CAUSE_ENV_REPAIR_TEST)]
        self.assertEqual(env_repair_kind(mine, "r1"), TEST_KIND)

    def test_kind_from_old_why_when_field_absent(self):
        mine = [_disp("r1", f"{ENV_REPAIR_WHY}: {TEST_RUN_WHY}")]
        self.assertEqual(env_repair_kind(mine, "r1"), TEST_KIND)

    def test_kind_defaults_to_gates_when_dispatch_missing(self):
        self.assertEqual(env_repair_kind([], "r1"), GATES_KIND)

    def test_retry_stops_at_cap_when_repairs_carry_field(self):
        mine = [_disp(f"r{i}", REWORDED, CAUSE_ENV_REPAIR_TEST) for i in range(ENV_REPAIR_MAX)]
        with mock.patch("pipeline.steps_env.tool_cmd", return_value="testrun"):
            self.assertIsNone(env_repair(A, "t1", "rnew", TEST_RUN_WHY, mine))

    def test_retry_counts_old_why_when_field_absent(self):
        mine = [_disp(f"r{i}", f"{ENV_REPAIR_WHY}: {TEST_RUN_WHY}") for i in range(ENV_REPAIR_MAX)]
        with mock.patch("pipeline.steps_env.tool_cmd", return_value="testrun"):
            self.assertIsNone(env_repair(A, "t1", "rnew", TEST_RUN_WHY, mine))


class GateReaders(unittest.TestCase):
    def test_task_gates_red_from_cause_field(self):
        mine = [_disp("g1", REWORDED, CAUSE_TASK_GATES)]
        self.assertTrue(_after_task_gates_red(mine))

    def test_task_gates_red_from_old_why_when_field_absent(self):
        mine = [_disp("g1", TASK_GATES_WHY)]
        self.assertTrue(_after_task_gates_red(mine))

    def test_task_gates_red_false_for_reworded_why_without_field(self):
        mine = [_disp("g1", REWORDED)]
        self.assertFalse(_after_task_gates_red(mine))

    def test_escalation_gate_runs_then_veto_when_gate_has_field(self):
        f = _rep("x", FAIL, role="dev")
        mine = [f, _disp("g1", REWORDED, CAUSE_ESCALATION_GATE), _rep("g1", FAIL)]
        with mock.patch("pipeline.steps_gate._gate_veto", return_value="VETO") as veto, mock.patch("pipeline.steps_gate._gate_script") as script:
            self.assertEqual(_gate_after_failure(A, TASK, mine, "rid", f, "R"), "VETO")
            veto.assert_called_once()
            script.assert_not_called()

    def test_escalation_gate_found_from_old_why_when_field_absent(self):
        f = _rep("x", FAIL, role="dev")
        mine = [f, _disp("g1", ESCALATION_GATE_WHY), _rep("g1", FAIL)]
        with mock.patch("pipeline.steps_gate._gate_veto", return_value="VETO") as veto, mock.patch("pipeline.steps_gate._gate_script"):
            self.assertEqual(_gate_after_failure(A, TASK, mine, "rid", f, "R"), "VETO")
            veto.assert_called_once()

    def test_no_gate_dispatch_runs_gate_script_when_why_reworded(self):
        f = _rep("x", FAIL, role="dev")
        mine = [f, _disp("g1", REWORDED)]
        with mock.patch("pipeline.steps_gate._gate_veto") as veto, mock.patch("pipeline.steps_gate._gate_script", return_value="SCRIPT") as script:
            self.assertEqual(_gate_after_failure(A, TASK, mine, "rid", f, "R"), "SCRIPT")
            script.assert_called_once()
            veto.assert_not_called()


class ResearchReaders(unittest.TestCase):
    def _mine(self, apply_disp):
        return [apply_disp, _rep("s1", DONE)]

    def test_apply_then_test_run_when_apply_has_field(self):
        mine = self._mine(_disp("s1", REWORDED, CAUSE_RESEARCH_APPLY))
        run = mock.Mock(return_value="RUN")
        with mock.patch("pipeline.steps_research.testrun_on", return_value=True):
            self.assertEqual(_next_research(A, TASK, mine, "rid", None, run), "RUN")
        run.assert_called_once()

    def test_apply_then_test_run_when_field_absent(self):
        mine = self._mine(_disp("s1", f"{RESEARCH_APPLY_WHY} (scout report)"))
        run = mock.Mock(return_value="RUN")
        with mock.patch("pipeline.steps_research.testrun_on", return_value=True):
            self.assertEqual(_next_research(A, TASK, mine, "rid", None, run), "RUN")

    def test_apply_not_recognised_when_reworded_without_field(self):
        mine = self._mine(_disp("s1", REWORDED))
        run = mock.Mock(return_value="RUN")
        with mock.patch("pipeline.steps_research.testrun_on", return_value=True):
            self.assertIsNone(_next_research(A, TASK, mine, "rid", None, run))
        run.assert_not_called()

    def test_test_run_already_done_ends_research_when_field_set(self):
        mine = [_disp("s1", REWORDED, CAUSE_RESEARCH_APPLY), _rep("s1", DONE), _disp("t2", REWORDED, CAUSE_TEST_RUN), _rep("t2", DONE)]
        run = mock.Mock(return_value="RUN")
        with mock.patch("pipeline.steps_research.testrun_on", return_value=True):
            self.assertIsNone(_next_research(A, TASK, mine, "rid", None, run))
        run.assert_not_called()


class WebtestReaders(unittest.TestCase):
    def _mine(self, test_disp=None):
        mine = [_disp("w1", "browser task", role=WEB_TESTER), _rep("w1", PASS, role=WEB_TESTER)]
        if test_disp is not None:
            mine += [test_disp, _rep(test_disp["id"], DONE)]
        return mine

    def test_test_run_started_when_none_yet(self):
        run = mock.Mock(return_value="RUN")
        with (
            mock.patch("pipeline.steps_phase.testrun_on", return_value=True),
            mock.patch("pipeline.steps_phase._stale_web_report", return_value=None),
            mock.patch("pipeline.steps_phase._test_run_script", run),
        ):
            self.assertEqual(_next_webtest(A, TASK, self._mine(), "rid"), "RUN")
        run.assert_called_once()

    def test_test_run_found_from_field_when_why_reworded(self):
        run = mock.Mock(return_value="RUN")
        mine = self._mine(_disp("t2", REWORDED, CAUSE_TEST_RUN))
        with (
            mock.patch("pipeline.steps_phase.testrun_on", return_value=True),
            mock.patch("pipeline.steps_phase._stale_web_report", return_value=None),
            mock.patch("pipeline.steps_phase._test_run_script", run),
        ):
            self.assertIsNone(_next_webtest(A, TASK, mine, "rid"))
        run.assert_not_called()

    def test_test_run_found_from_old_why_when_field_absent(self):
        run = mock.Mock(return_value="RUN")
        mine = self._mine(_disp("t2", f"{TEST_RUN_WHY} (web report)"))
        with (
            mock.patch("pipeline.steps_phase.testrun_on", return_value=True),
            mock.patch("pipeline.steps_phase._stale_web_report", return_value=None),
            mock.patch("pipeline.steps_phase._test_run_script", run),
        ):
            self.assertIsNone(_next_webtest(A, TASK, mine, "rid"))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
