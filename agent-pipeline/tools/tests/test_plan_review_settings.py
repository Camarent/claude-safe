"""The plan-reviewer agent file: front matter and report format."""

import os
import unittest

AGENT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents", "plan-reviewer.md")


class PlanReviewerAgentTest(unittest.TestCase):
    def setUp(self):
        with open(AGENT_FILE, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_front_matter(self):
        self.assertTrue(self.text.startswith("---\nname: plan-reviewer\n"))
        self.assertIn("\nmodel: haiku\n", self.text)
        self.assertIn("\ntools: Read, Grep, Glob, Bash, Write\n", self.text)

    def test_report_format(self):
        for word in ("`DONE` (no gaps)", "`FAIL` (one or more gaps)", "`BLOCKED` ("):
            self.assertIn(word, self.text)
        self.assertIn("GAP: <text>", self.text)
        self.assertIn("GAP-TASKS: <n>", self.text)
