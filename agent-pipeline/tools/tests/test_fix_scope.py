"""After an examiner failed one entry, the fix plan replans that entry only: the brief says so, and the start check reads it back."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan, plan_start_gate
from tests.support.entry_stage import L7, L8

ROWS = ("- task-1 L7: keep the rows - review: task", "- task-2 L8: count - review: task")


class FixScopeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.root = tmp.name
        self.stage = Path(self.root, ".work", "f")
        (self.stage / "feedback").mkdir(parents=True)
        (self.stage / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        Path(self.root, "pipeline.json").write_text("{}", encoding="utf-8")

    def problems(self, *titles, **later):
        """The start check of fix-plan-1, whose tasks have TITLES, after the examiner failed L7. LATER: a second-look verdict."""
        for n, title in enumerate(titles, 3):
            (self.stage / f"task-{n}.md").write_text(f"# task-{n}: {title}\nOrigin: fix-plan\n\nTest: x\nDone: y\n", encoding="utf-8")
        rows = [*ROWS, *(f"- task-{n} {title} - review: task" for n, title in enumerate(titles, 3))]
        (self.stage / "TASKS.md").write_text("# f\n\n## Tasks\n" + "\n".join(rows) + "\n", encoding="utf-8")
        verdicts = {"audit-exam-L7": "FIXES", "audit-exam-L8": "CLEAN", **{f"audit-exam-{k}-2": v for k, v in later.items()}}
        evs = [{"ev": "report", "task": task, "verdict": verdict} for task, verdict in verdicts.items()]
        evs.append({"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "known": ["task-1", "task-2"]})
        return plan_start_gate.fix_round_problems(str(self.stage), evs, "fix-plan-1")

    def test_a_plan_for_the_failed_entry_passes(self):
        self.assertEqual(self.problems("L7: drop the cut row"), [])

    def test_a_plan_that_leaves_it_out_or_touches_a_met_entry_is_refused(self):
        probs = self.problems("L8: count again")
        self.assertEqual(len(probs), 2, probs)
        self.assertIn("the examiner failed L7", probs[0])
        self.assertIn("replan only L7", probs[1])

    def test_a_later_round_is_not_held_to_the_examiners(self):
        self.assertEqual(self.problems("L8: a new alert", L7="CLEAN"), [])

    def test_the_brief_replans_that_entry_only_and_asks_for_no_other_header(self):
        a = argparse.Namespace(dir=self.root, stage="f")
        prompt = audit_fix_plan.fix_step(a, [], "fix-plan-1", [], "the audits found items.", "fix-plan-1", "why")["prompt"]
        for text in (L7, L8, "replan that entry only", "Skip the report section `## Outside the entries (not blocking)`", "The exception: a critical or high"):
            self.assertIn(text, prompt)
        self.assertNotIn("Fault-class", prompt)
        self.assertNotIn("cards/", json.dumps(prompt))


if __name__ == "__main__":
    unittest.main()
