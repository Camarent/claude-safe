"""A reviewer finding `SPEC-CONFLICT: <what contradicts the plan>` asks the lead (ask_main): no dev round, no architect round, and no failed review round is counted."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import e1, steps_history
from tests.support.task_gates import _SeqBase, dev, done, ev


def reviewer(i, model="haiku"):
    return ev("dispatch", id=i, agent="reviewer", role="reviewer", model=model, why=None, free=False)


class SpecConflictTest(_SeqBase):
    def report(self, name, text):
        p = Path(self.d, name)
        p.write_text(text, encoding="utf-8")
        return str(p)

    def rfail(self, i, text="VERDICT: FAIL\nwrong 1\n"):
        return ev("report", id=i, role="reviewer", verdict="FAIL", file=self.report(f"r-{i}.md", text))

    def test_regex_needs_own_line(self):
        self.assertTrue(steps_history.SPEC_CONFLICT_RE.search("VERDICT: FAIL\nSPEC-CONFLICT: the Done line bans a partial merge\n"))
        self.assertIsNone(steps_history.SPEC_CONFLICT_RE.search("see SPEC-CONFLICT: x in the text\n"))

    def test_spec_conflict_asks_lead(self):
        r = self.nxt([dev("a1"), done("a1"), reviewer("a2"), self.rfail("a2", "VERDICT: FAIL\nSPEC-CONFLICT: the Done line bans a partial merge\n")])
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("a partial merge", r["message"])
        self.assertIn("SPEC-CONFLICT", r["message"])

    def test_spec_conflict_no_dev_round(self):
        r = self.nxt([dev("a1"), done("a1"), reviewer("a2"), self.rfail("a2", "VERDICT: FAIL\nSPEC-CONFLICT: x\n")])
        self.assertNotEqual(self.who(r), ("dispatch", "dev", "haiku"))
        self.assertNotEqual(r.get("agent"), "architect")

    def test_spec_conflict_not_a_failed_round(self):
        mine = [dev("a1"), done("a1"), reviewer("a2"), self.rfail("a2", "SPEC-CONFLICT: x\n"), reviewer("a4"), self.rfail("a4")]
        self.assertEqual(steps_history._failed_rounds(mine), 1)
        self.assertEqual(e1._failed_review_rounds(mine), 1)

    def test_plain_fail_still_goes_to_dev(self):
        r = self.nxt([dev("a1"), done("a1"), reviewer("a2"), self.rfail("a2")])
        self.assertEqual(self.who(r), ("dispatch", "dev", "haiku"))
        self.assertEqual(steps_history._failed_rounds([dev("a1"), done("a1"), reviewer("a2"), self.rfail("a2")]), 1)


if __name__ == "__main__":
    unittest.main()
