"""fixer.md: frontmatter, read order, decision frame, causes, statuses and report format stay in the agent file."""

import os
import unittest

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")

CAUSES = ("plan", "code", "pipeline", "environment", "flaky", "reviewer", "other")
STATUSES = ("fixed", "partial", "needs-lead", "needs-owner")
HEADER_FIELDS = ("ask id:", "step:", "cause:", "status:", "proof command:")
FRAME_STEPS = ("a. Read the block", "b. Classify", "c. Act", "d. Run the proof", "e. Write the fix report")
ACTION_PHRASES = (
    "orch retry",
    "orch skip step",
    "wave run",
    "direct edit",
    "under the repository rules and the dev check",
    "repository instructions",
    "guideline files",
)
READ_PHRASES = ("BLOCKED and ESCALATE files", "`ask` event", "ask report files", "TASKS.md", "metrics file")
HONESTY_PHRASES = ("Report only what you ran", "Never mark a test skipped to pass it", "Never write fixed")
STOP_PHRASES = ("The proof command passes", "A second cause shows up", "needs a redesign")
BACKLOG_PHRASE = "One entry per cause"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class FixerAgent(unittest.TestCase):
    def setUp(self):
        self.text = read(os.path.join(AGENTS, "fixer.md"))
        self.front = self.text.split("---", 2)[1]

    def test_frontmatter_matches_publisher_shape(self):
        publisher = read(os.path.join(AGENTS, "publisher.md")).split("---", 2)[1]
        for key in ("name:", "description:", "tools:", "model:", "effort:"):
            self.assertIn(key, self.front)
            self.assertIn(key, publisher)
        self.assertIn("name: fixer", self.front)

    def test_frontmatter_tools_include_edit_for_direct_fixes(self):
        tools = next(ln for ln in self.front.splitlines() if ln.startswith("tools:"))
        self.assertIn("Edit", tools)
        self.assertIn("Bash", tools)

    def test_read_order_names_every_source(self):
        for phrase in READ_PHRASES:
            self.assertIn(phrase, self.text, f"read order missing: {phrase}")

    def test_decision_frame_is_a_to_e_in_order(self):
        positions = []
        for step in FRAME_STEPS:
            self.assertIn(step, self.text, f"decision frame missing: {step}")
            positions.append(self.text.index(step))
        self.assertEqual(positions, sorted(positions))

    def test_per_cause_actions_are_named(self):
        for phrase in ACTION_PHRASES:
            self.assertIn(phrase, self.text, f"action missing: {phrase}")

    def test_every_cause_is_listed(self):
        for cause in CAUSES:
            self.assertIn(f"{cause}:", self.text, f"cause missing: {cause}")

    def test_every_status_is_listed(self):
        for status in STATUSES:
            self.assertIn(status, self.text, f"status missing: {status}")

    def test_report_header_fields_in_order(self):
        block = self.text[self.text.index("Fix report format.") :]
        block = block[: block.index("Then a short body")]
        positions = []
        for field in HEADER_FIELDS:
            self.assertIn(field, block, f"header field missing: {field}")
            positions.append(block.index(field))
        self.assertEqual(positions, sorted(positions))

    def test_redesign_goes_to_needs_lead(self):
        self.assertIn("needs-lead", self.text)
        self.assertIn("redesign", self.text)

    def test_generic_pipeline_fix_names_configuration(self):
        self.assertIn("Generic pipeline fixes", self.text)
        self.assertIn("pipeline.configuration", self.text)

    def test_honesty_rules_present(self):
        for phrase in HONESTY_PHRASES:
            self.assertIn(phrase, self.text, f"honesty rule missing: {phrase}")

    def test_when_to_stop_present(self):
        for phrase in STOP_PHRASES:
            self.assertIn(phrase, self.text, f"stop rule missing: {phrase}")

    def test_backlog_line_rule_present(self):
        self.assertIn(BACKLOG_PHRASE, self.text)
        self.assertIn("backlog.md", self.text)
        self.assertIn("fix_report.py backlog --cause C --sentence S --done D --report R", self.text)

    def test_report_names_changed_files_and_commits_them(self):
        self.assertIn("\nfiles: <repo-relative", self.text)
        self.assertIn("wt.py commit", self.text)

    def test_red_wave_merge_closes_through_close_batch(self):
        self.assertIn("--close-batch", self.text)
        self.assertIn("no orch retry", self.text)

    def test_names_no_allowlist_or_denylist(self):
        lowered = self.text.lower()
        self.assertNotIn("allowlist", lowered)
        self.assertNotIn("denylist", lowered)


if __name__ == "__main__":
    unittest.main()
