"""pipeline.steps behaviour: the gate veto, run_phase, the webtest task type and next_step keep their output on small fixtures."""

import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps, steps_gate, steps_phase
from pipeline.configuration import DONE, GATE_PLAN_ERROR


class GateVeto(unittest.TestCase):
    def _veto(self, text):
        with tempfile.TemporaryDirectory() as d:
            rep = os.path.join(d, "gate.md")
            with open(rep, "w", encoding="utf-8") as fh:
                fh.write(text)
            a = types.SimpleNamespace(dir=d, stage="s", orch_events=[])
            return steps_gate._gate_veto(a, {"id": "task-1"}, {"file": "fail.md"}, {"file": rep})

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
        r = steps_phase.run_phase(a, [], [steps_phase.step("x", "script", None, "cmd x", [DONE]), steps_phase.step("y", "script", None, "cmd y", [DONE])], 4)
        assert r is not None  # the two unsatisfied steps dispatch; None would fail the lines below
        self.assertEqual(r["action"], "dispatch")
        self.assertEqual([d["id"] for d in r["dispatches"]], ["a5", "a6"])
        self.assertEqual([d["prompt"] for d in r["dispatches"]], ["cmd x", "cmd y"])

    def test_pause_step_asks_the_lead_with_its_prompt(self):
        a = types.SimpleNamespace(dir=".", stage="s")
        pause = {**steps_phase.step("p", "lead", None, "merge to master?", [DONE]), "pause": True}
        r = steps_phase.run_phase(a, [], [pause], 0)
        self.assertEqual(r, {"action": "ask_main", "message": "merge to master?"})


class WebtestType(unittest.TestCase):
    def _is_webtest(self, header):
        with tempfile.TemporaryDirectory() as d:
            sd = os.path.join(d, ".work", "s")
            os.makedirs(sd)
            with open(os.path.join(sd, "task-1.md"), "w", encoding="utf-8") as fh:
                fh.write(f"# task-1\n{header}\n")
            return steps_phase.is_webtest(types.SimpleNamespace(dir=d, stage="s"), {"id": "task-1"})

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
