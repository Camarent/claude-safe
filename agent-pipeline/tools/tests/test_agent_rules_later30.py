"""Agent rule text, later-clear-30: one Done item per case, reply-stubs fixtures, alternatives in review.

The agent prompts have no code under test: each test checks that one rule line stays in its agent file.
"""

import os
import unittest

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")


def read(name):
    with open(os.path.join(AGENTS, name), encoding="utf-8") as f:
        return f.read()


def rule_lines(text, *terms):
    """Lines of text that hold every term (case-insensitive)."""
    return [line for line in text.splitlines() if all(t.lower() in line.lower() for t in terms)]


class BacklogThirtyAgentRules(unittest.TestCase):
    def setUp(self):
        self.architect = read("architect.md")
        self.reviewer = read("reviewer.md")

    def test_c1_architect_cases_are_numbered_items_with_their_test(self):
        self.assertTrue(rule_lines(self.architect, "cases or alternatives", "its own numbered item", "the test that proves it"))

    def test_c2_architect_reply_format_lists_stub_fixtures(self):
        self.assertTrue(rule_lines(self.architect, "reply-format", "test fixture", "stubs"))

    def test_c2_architect_inventory_task_gets_candidate_list(self):
        self.assertTrue(rule_lines(self.architect, "haiku inventory", "inventory_candidates.py"))

    def test_c3_reviewer_checks_each_alternative_in_first_round(self):
        self.assertTrue(rule_lines(self.reviewer, "alternatives", "first round", "every missing case"))


if __name__ == "__main__":
    unittest.main()
