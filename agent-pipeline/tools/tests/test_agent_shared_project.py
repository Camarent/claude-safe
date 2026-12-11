"""Shared agent rules: a pipeline change must work in another project that uses the shared pipeline.

The agent prompts have no code under test: their rule text is the artifact. The phrase is the rule the agent keeps.
Rules stay generic: no project path or name in them.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PIPELINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AGENTS = os.path.join(PIPELINE, "agents")
SHARED_PHRASE = "another project that uses the shared pipeline"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def rule_lines(text, *terms):
    """Lines of text that hold every term (case-insensitive)."""
    return [line for line in text.splitlines() if all(t.lower() in line.lower() for t in terms)]


class AgentSharedProject(unittest.TestCase):
    def test_c1_plan_reviewer_asks_about_another_project(self):
        self.assertTrue(rule_lines(read(os.path.join(AGENTS, "plan-reviewer.md")), SHARED_PHRASE))

    def test_c1_reviewer_asks_about_another_project(self):
        self.assertTrue(rule_lines(read(os.path.join(AGENTS, "reviewer.md")), SHARED_PHRASE))

    def test_c1_arch_auditor_asks_about_another_project(self):
        self.assertTrue(rule_lines(read(os.path.join(AGENTS, "arch-auditor.md")), SHARED_PHRASE))

    def test_c2_architect_plan_names_which_projects_get_the_change(self):
        text = read(os.path.join(AGENTS, "architect.md"))
        self.assertTrue(rule_lines(text, "names which projects"))
        self.assertTrue(rule_lines(text, SHARED_PHRASE))


if __name__ == "__main__":
    unittest.main()
