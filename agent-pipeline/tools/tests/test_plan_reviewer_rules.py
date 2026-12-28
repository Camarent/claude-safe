"""plan-reviewer.md rules: GAP for uncited symbols and for external-signal Done lines; front matter kept.

The agent prompt has no code under test: its rule text is the artifact, so these tests check the rule text
(kept as rule-text checks: each phrase is a rule the reviewer must keep).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

AGENT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents", "plan-reviewer.md")
PRACTICE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "practices", "plan-review.md")


class PlanReviewerRules(unittest.TestCase):
    def setUp(self):
        with open(AGENT, encoding="utf-8") as f:
            self.text = f.read()

    def test_uncited_symbol_gap_phrase(self):
        self.assertIn("uncited symbol", self.text)

    def test_external_signal_done_gap_phrase(self):
        self.assertIn("what code must change", self.text)

    def test_front_matter_unchanged(self):
        front = self.text.split("\n---\n", 1)[0]
        self.assertTrue(front.startswith("---\nname: plan-reviewer\n"), front)
        self.assertIn("\nmodel: haiku", front)

    def test_report_format_lines_unchanged(self):
        self.assertIn("- one line per gap: `GAP: <text>`", self.text)
        self.assertIn("`VERDICT: DONE` (no gaps), `VERDICT: FAIL` (one or more gaps)", self.text)
        self.assertIn("- the first line of the report: `VERDICT: DONE`", self.text)

    def test_test_line_gate_usage_rule(self):
        self.assertIn("Check each `Test:` line against the usage of its gate script (`gate_usage`)", self.text)
        self.assertIn("no file path where the script takes none", self.text)

    def test_ui_flag_rule(self):
        self.assertIn("Check each `UI:` flag against the predicted paths and the title", self.text)
        self.assertIn("touched UI paths need `UI: yes` plus a UI title", self.text)

    def test_done_criteria_negative_case_check(self):
        self.assertIn("Check each Done criterion's test setup against the other criteria's negative cases", self.text)
        self.assertIn("(one says no sender means no file, another runs sender-none and expects the file)", self.text)

    def test_practice_names_gate_usage_and_ui_check(self):
        with open(PRACTICE, encoding="utf-8") as f:
            practice = f.read()
        self.assertIn("gate_usage", practice)
        self.assertIn("`UI:`", practice)


if __name__ == "__main__":
    unittest.main()
