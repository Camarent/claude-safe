"""Characterization of the steps.py split: every name steps.py defined before the split stays importable from pipeline.steps, the moved
groups keep their behaviour on small fixtures, and every pipeline/steps*.py module stays under 500 lines."""

import glob
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps
from pipeline.configuration import DONE, GATE_PLAN_ERROR

PIPELINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
LINE_LIMIT = 500

# names steps.py defined (defs, classes, assigns) before the split, pinned as they were
HEAD_DEFINED = [
    "_task_type",
    "is_report",
    "_disp",
    "_dirty_rework",
    "_disp_reviewer",
    "_same_head_fail",
    "_dispatch_head",
    "_no_commit_ask",
    "_test_run_script",
    "_after_dev",
    "GATES_LINE",
    "_gates_rework",
    "_taskgates_script",
    "_quality_or_review",
    "_to_review",
    "_preflight_script",
    "_script_fails",
    "_prereview_or_review",
    "DIFF_SHA_RE",
    "_prereview_done",
    "_pre_review_diff",
    "_files_unchanged",
    "PLAN_GAP_RE",
    "_plan_gap",
    "NO_FIX_RE",
    "_no_fix",
    "_no_edit_first_run",
    "straight_to_sonnet",
    "_test_run",
    "_evidence_green",
    "_after_dev_other",
    "_checks_blocked",
    "_after_verify",
    "_gap_text",
    "_reviewer_before",
    "_script_followup",
    "_after_reviewer",
    "_docfix_done",
    "_after_script",
    "_env_red",
    "_main_dirt_cleared",
    "_after_test",
    "_taskgate_fails",
    "_taskgates_all",
    "_after_taskgates",
    "_after_plan_fix",
    "_tries",
    "next_step",
    "GATE_FAILURES",
    "_paid_dev_retry",
    "_after_task_gates_red",
    "_judge_applies",
    "_gate",
    "_gate_after_failure",
    "_events_after",
    "_gate_files",
    "_gate_script",
    "GATE_VERDICT_RE",
    "_gate_veto",
    "_is_lead_retry",
    "_lead_retry_prefix",
    "_last_report_is_dev_escalate",
    "is_webtest",
    "_branch_head",
    "_stale_web_report",
    "_next_webtest",
    "_next_step",
    "_after_last",
    "gate_on",
    "prereview_skip",
    "task_gates_on",
    "prereview_on",
    "step",
    "ALWAYS_SCRIPT",
    "ops_as_script",
    "_phase_dispatch",
    "_phase_failed_ask",
    "_phase_passed",
    "_phase_step",
    "run_phase",
    "last_verdict",
]


class HeadNamesImportable(unittest.TestCase):
    def test_every_head_defined_name_importable_from_steps(self):
        missing = [n for n in HEAD_DEFINED if not hasattr(steps, n)]
        self.assertEqual(missing, [])


class ModuleSize(unittest.TestCase):
    def test_every_steps_module_under_limit(self):
        over = []
        for path in sorted(glob.glob(os.path.join(PIPELINE, "steps*.py"))):
            with open(path, encoding="utf-8") as fh:
                n = len(fh.read().splitlines())
            if n >= LINE_LIMIT:
                over.append(f"{os.path.basename(path)}={n}")
        self.assertEqual(over, [])


class GateVeto(unittest.TestCase):
    def _veto(self, text):
        with tempfile.TemporaryDirectory() as d:
            rep = os.path.join(d, "gate.md")
            with open(rep, "w", encoding="utf-8") as fh:
                fh.write(text)
            a = types.SimpleNamespace(dir=d, stage="s", orch_events=[])
            return steps._gate_veto(a, {"id": "task-1"}, {"file": "fail.md"}, {"file": rep})

    def test_plan_error_verdict_sends_the_brief_back_to_the_lead(self):
        r = self._veto(f"VERDICT: FAIL\njudge FAIL [{GATE_PLAN_ERROR}]: the brief is wrong\n")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("plan error: the brief is wrong; the brief must change", r["message"])

    def test_plain_verdict_names_the_local_judge(self):
        r = self._veto("VERDICT: FAIL\njudge FAIL: nothing to fix\n")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("escalation vetoed by the local judge (nothing to fix)", r["message"])


class RunPhase(unittest.TestCase):
    def test_unsatisfied_steps_dispatch_with_ids_after_n(self):
        a = types.SimpleNamespace(dir=".", stage="s")
        r = steps.run_phase(a, [], [steps.step("x", "script", None, "cmd x", [DONE]), steps.step("y", "script", None, "cmd y", [DONE])], 4)
        assert r is not None  # the two unsatisfied steps dispatch; None would fail the lines below
        self.assertEqual(r["action"], "dispatch")
        self.assertEqual([d["id"] for d in r["dispatches"]], ["a5", "a6"])
        self.assertEqual([d["prompt"] for d in r["dispatches"]], ["cmd x", "cmd y"])

    def test_pause_step_asks_the_lead_with_its_prompt(self):
        a = types.SimpleNamespace(dir=".", stage="s")
        pause = {**steps.step("p", "lead", None, "merge to master?", [DONE]), "pause": True}
        r = steps.run_phase(a, [], [pause], 0)
        self.assertEqual(r, {"action": "ask_main", "message": "merge to master?"})


class WebtestType(unittest.TestCase):
    def _is_webtest(self, header):
        with tempfile.TemporaryDirectory() as d:
            sd = os.path.join(d, ".work", "s")
            os.makedirs(sd)
            with open(os.path.join(sd, "task-1.md"), "w", encoding="utf-8") as fh:
                fh.write(f"# task-1\n{header}\n")
            return steps.is_webtest(types.SimpleNamespace(dir=d, stage="s"), {"id": "task-1"})

    def test_webtest_header_is_a_webtest_task(self):
        self.assertTrue(self._is_webtest("Type: webtest"))

    def test_code_header_is_not(self):
        self.assertFalse(self._is_webtest("Type: code"))


class NextStep(unittest.TestCase):
    def test_first_step_of_a_fresh_task_dispatches_the_dev(self):
        with tempfile.TemporaryDirectory() as d:
            a = types.SimpleNamespace(dir=d, stage="s", orch_events=[])
            r = steps.next_step(a, {"id": "task-1"}, [], "a1")
        assert r is not None  # a fresh task always dispatches its dev; None would fail the lines below
        self.assertEqual(r["action"], "dispatch")
        self.assertEqual(r["agent"], "dev")
        self.assertEqual(r["id"], "a1")


if __name__ == "__main__":
    unittest.main()
