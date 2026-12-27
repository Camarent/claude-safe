"""The plan-gap cause tag: report_marks.PLAN_GAP_RE reads the optional tag of a dev ESCALATE line, and retro/block_causes lists the gap causes by tag."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pipeline import report_marks
from retro import block_causes

TAGGED = "ESCALATE: PLAN GAP: missing: src/api/route.py is created by no task (brief.md:12)"
UNTAGGED = "ESCALATE: PLAN GAP - the Test line names a file that does not exist"  # an old report line, no tag
NOT_A_GAP = ["ESCALATE: the plan is fine but the gate is red", "ESCALATE: gate red after 2 tries"]


class PlanGapRegexTest(unittest.TestCase):
    def test_tagged_line_matches_and_captures_the_tag(self):  # mutation check: dropping the tag group makes this fail
        m = report_marks.PLAN_GAP_RE.search(TAGGED)
        self.assertEqual(m.group(1) if m else None, "missing")

    def test_every_tag_of_the_dev_format_is_captured(self):
        for tag in ("missing", "wrong-name", "test-line", "other"):
            m = report_marks.PLAN_GAP_RE.search(f"ESCALATE: PLAN GAP: {tag}: x.md:1")
            self.assertEqual(m.group(1) if m else None, tag)

    def test_old_untagged_line_still_matches_with_no_tag(self):
        m = report_marks.PLAN_GAP_RE.search(UNTAGGED)
        self.assertIsNotNone(m)
        self.assertIsNone(m.group(1) if m else "no match")

    def test_non_gap_escalate_line_stays_unmatched(self):
        for line in NOT_A_GAP:
            self.assertIsNone(report_marks.PLAN_GAP_RE.search(line), line)

    def test_cause_of_names_the_tag(self):
        self.assertEqual(block_causes.cause_of("PLAN GAP: wrong-name: the route differs"), "plan gap: wrong-name")

    def test_cause_of_untagged_gap_and_gate_named_gap(self):
        self.assertEqual(block_causes.cause_of("plan gap - the Test line is wrong"), "plan gap: untagged")
        self.assertEqual(block_causes.cause_of("plan gap: missing: the gate script"), "plan gap: missing")

    def test_count_lists_the_gap_cause_only_when_seen(self):
        events = [
            {"ev": "report", "verdict": "BLOCKED", "reason": "plan gap: test-line: x"},
            {"ev": "report", "verdict": "BLOCKED", "reason": "gate red after 2 tries"},
        ]
        counts = block_causes.count(events)
        self.assertEqual(counts["plan gap: test-line"], 1)
        self.assertNotIn("plan gap: missing", counts)
        self.assertEqual(sum(counts.values()), 2)


if __name__ == "__main__":
    unittest.main()
