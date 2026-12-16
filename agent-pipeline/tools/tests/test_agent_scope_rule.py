"""Predicted paths are soft scope: dev never blocks on them, reviewer never fails on them, neither mentions "minimal"."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_run  # path set up above, as the sibling brief tests do

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")


def read(name):
    with open(os.path.join(AGENTS, name), encoding="utf-8") as f:
        return f.read()


class AgentScopeRule(unittest.TestCase):
    def test_dev_never_blocks_on_paths(self):
        text = read("dev.md")
        self.assertIn("never a reason to return BLOCKED or ESCALATE", text)

    def test_reviewer_never_fails_on_paths(self):
        text = read("reviewer.md")
        self.assertIn("never FAIL for being outside the predicted paths", text)

    def test_architect_states_soft_scope_not_ban(self):
        text = read("architect.md")
        self.assertIn("Predicted paths are a recommendation (soft scope), not a fence", text)
        self.assertIn("A code task whose work sits next to a shared module names its boundary", text)
        self.assertIn("Scope: X only, do not touch Y", text)
        for phrase in ("never touch", "must not touch"):
            self.assertNotIn(phrase, text.lower(), phrase)

    def test_brief_checklist_names_scope_boundary(self):
        self.assertIn("Scope: X only, do not touch Y", plan_run.BRIEF_CHECKLIST)
        self.assertIn("shared module", plan_run.BRIEF_CHECKLIST)

    def test_no_minimal_in_scope_rules(self):
        for name in ("dev.md", "reviewer.md"):
            self.assertNotIn("minimal", read(name).lower(), name)


if __name__ == "__main__":
    unittest.main()
