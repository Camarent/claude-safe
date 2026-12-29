"""Shared agent rules: a task that replaces a path lists every existing variant of it, each with a test.

The agent prompts have no code under test: their rule text is the artifact. The phrase is the rule the agent keeps.
Rules stay generic: no project path or name in them.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PIPELINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AGENTS = os.path.join(PIPELINE, "agents")
PRACTICES = os.path.join(PIPELINE, "practices")
BULLET_CAP = 400
# the architect rule is trigger-only: it lives in the rare rules file, which architect.md names with its trigger
ARCHITECT_RARE = os.path.join(AGENTS, "architect", "rare-rules.md")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def rule_lines(text, *terms):
    """Lines of text that hold every term (case-insensitive)."""
    return [line for line in text.splitlines() if all(t.lower() in line.lower() for t in terms)]


class VariantRules(unittest.TestCase):
    def test_c1_architect_bullet_lists_every_variant_of_a_replaced_path(self):
        bullets = rule_lines(read(ARCHITECT_RARE), "replaces an existing path", "variant")
        self.assertEqual(len(bullets), 1)
        self.assertLessEqual(len(bullets[0]), BULLET_CAP)
        self.assertTrue(rule_lines(read(os.path.join(AGENTS, "architect.md")), "architect/rare-rules.md", "replaced path"))

    def test_c1_architect_bullet_names_user_facing_variants_and_a_test_each(self):
        text = read(ARCHITECT_RARE)
        self.assertTrue(rule_lines(text, "user-facing variant", "the brief never names"))
        self.assertTrue(rule_lines(text, "numbered item", "the test that proves it"))

    def test_c2_planner_brief_template_asks_for_variants_and_a_test_each(self):
        planning = read(os.path.join(PRACTICES, "planning.md"))
        self.assertTrue(rule_lines(planning, "Planner brief template", "every existing user-facing variant"))
        self.assertTrue(rule_lines(planning, "user-facing variant", "requires a test for each"))


if __name__ == "__main__":
    unittest.main()
