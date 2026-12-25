"""Agent rule text, later-clear-41: planner rules on Done call sites and shared-function callers.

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


class BacklogFortyOneAgentRules(unittest.TestCase):
    def setUp(self):
        self.architect = read("architect.md")

    def test_c1_done_names_behaviour_and_test_not_call_site(self):
        self.assertTrue(rule_lines(self.architect, "Done:", "call site", "dev's choice"))

    def test_c2_shared_function_change_lists_every_caller_tests(self):
        self.assertTrue(rule_lines(self.architect, "shared", "every caller", "Affected tests:"))


if __name__ == "__main__":
    unittest.main()
