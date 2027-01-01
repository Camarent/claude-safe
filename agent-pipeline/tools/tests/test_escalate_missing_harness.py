"""A dev ESCALATE for a missing harness or fixture: one Haiku retry, then a plan gap for the lead (no Sonnet dispatch)."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps

TASK = {"id": "task-1", "owner_sonnet": False, "review_sonnet": False}
HARNESS_REASON = "the test harness is missing for the parser fixture"
OTHER_REASON = "the spec contradicts itself"


def ev(kind, **kw):
    return {"ev": kind, "task": "task-1", **kw}


def dispatch(i, role, model="haiku"):
    return ev("dispatch", id=i, agent=role, role=role, model=model)


class EscalateMissingHarnessTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.a = SimpleNamespace(stage="s", dir=self.d)
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")

    def report(self, name, reason):
        path = Path(self.d, name)
        path.write_text(f"VERDICT: ESCALATE\nESCALATE: {reason}\n", encoding="utf-8")
        return ev("report", id=name.split(".")[0], role="dev", verdict="ESCALATE", file=str(path), reason=reason)

    def nxt(self, mine):
        return steps.next_step(self.a, TASK, mine, "a9")

    def test_first_missing_harness_escalate_retries_on_haiku(self):
        mine = [dispatch("a1", "dev"), self.report("a1.md", HARNESS_REASON)]
        r = self.nxt(mine)
        self.assertEqual((r["agent"], r["model"]), ("dev", "haiku"))

    def test_second_missing_harness_escalate_records_a_plan_gap_for_the_lead(self):
        mine = [dispatch("a1", "dev"), self.report("a1.md", HARNESS_REASON), dispatch("a2", "dev"), self.report("a2.md", HARNESS_REASON)]
        r = self.nxt(mine)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("PLAN GAP", r["message"])
        self.assertIn("harness", r["message"])

    def test_other_escalate_reason_still_climbs_to_sonnet(self):
        mine = [dispatch("a1", "dev"), self.report("a1.md", OTHER_REASON)]
        r = self.nxt(mine)
        self.assertEqual((r["agent"], r["model"]), ("dev", "sonnet"))

    def test_no_harness_changes_needed_is_not_a_missing_harness(self):
        mine = [dispatch("a1", "dev"), self.report("a1.md", "no harness changes needed, the spec contradicts itself")]
        r = self.nxt(mine)
        self.assertEqual((r["agent"], r["model"]), ("dev", "sonnet"))


if __name__ == "__main__":
    unittest.main()
