"""architect rare-rules: the dependency-release rule names the fix(deps) PR title."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import TOOLS_DIR

RARE_RULES = os.path.join(os.path.dirname(TOOLS_DIR), "agents", "architect", "rare-rules.md")


class DependencyReleaseRule(unittest.TestCase):
    def setUp(self):
        with open(RARE_RULES, encoding="utf-8") as f:
            self.text = f.read()
        self.rule = next(
            (line for line in self.text.splitlines() if line.startswith("- Dependency release:")),
            "",
        )

    def test_rule_present_once(self):
        self.assertEqual(self.text.count("- Dependency release:"), 1)

    def test_rule_names_fix_deps_title(self):
        self.assertIn("names `fix(deps):` as the PR title", self.rule)

    def test_rule_says_chore_title_gives_no_release(self):
        self.assertIn("A `chore(...)` title gives no release in title_level", self.rule)


if __name__ == "__main__":
    unittest.main()
