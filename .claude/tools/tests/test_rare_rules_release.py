"""architect rare-rules: the dependency-release rule names the fix(deps) PR title.

The rule is prompt text, so its presence is checked as text (the rule is the artifact under test). The two title
claims are also run through title_level, so the rule's wording is tied to the release code's behaviour.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import TOOLS_DIR, title_level

RARE_RULES = os.path.join(os.path.dirname(TOOLS_DIR), "agents", "architect", "rare-rules.md")
FILE = {"path": "pkg/__init__.py", "pattern": r'__version__ = "(?P<version>\d+\.\d+\.\d+)"'}
CFG = {"release": {"version_files": [FILE]}}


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
        self.assertEqual(title_level(CFG, "fix(deps): bump lib"), "patch")

    def test_rule_says_chore_title_gives_a_patch(self):
        self.assertIn("A `chore(...)` title releases a patch in title_level", self.rule)
        self.assertEqual(title_level(CFG, "chore(deps): bump lib"), "patch")


if __name__ == "__main__":
    unittest.main()
