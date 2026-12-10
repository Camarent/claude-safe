"""The architect and the planning practice pick the fix PR type unless the brief names a release level."""

import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTS = os.path.join(HERE, "..", "..", "agents")
PRACTICES = os.path.join(HERE, "..", "..", "practices")

RULE_PHRASES = ("release: minor", "release: major", "fix")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def assert_pr_type_rule(testcase, text, label):
    for phrase in RULE_PHRASES:
        testcase.assertIn(phrase, text, f"{label} lacks {phrase!r}")


class ArchitectPrType(unittest.TestCase):
    def test_architect_names_fix_default(self):
        assert_pr_type_rule(self, read(os.path.join(AGENTS, "architect.md")), "architect.md")

    def test_planning_names_fix_default(self):
        assert_pr_type_rule(self, read(os.path.join(PRACTICES, "planning.md")), "planning.md")

    def test_rule_check_fails_without_sentence(self):
        # mutation check: text without the rule sentence must fail the assert helper
        with self.assertRaises(AssertionError):
            assert_pr_type_rule(self, "- `stage-init --pr-title`: public-quality PR title.", "stripped")


if __name__ == "__main__":
    unittest.main()
