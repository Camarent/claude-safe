"""The auditor and reviewer agent files name the four clean-code areas; the auditor file names the linter-rule report line."""

import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTS = os.path.join(HERE, "..", "..", "agents")
ARCH_AUDITOR = os.path.join(AGENTS, "arch-auditor.md")
REVIEWER = os.path.join(AGENTS, "reviewer.md")

# Phrases (lower case) each agent file must name: one per clean-code area.
CLEAN_CODE_ITEMS = ("magic literal", "shortcut comment", "comment quality", "naming and function shape")
LINTER_LINE_ITEMS = ("linter rule", "enabled", "missing rule")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def missing_items(text, items=CLEAN_CODE_ITEMS):
    """The phrases in items that text does not name (case-insensitive); empty when all are named."""
    lowered = text.lower()
    return [item for item in items if item not in lowered]


class CleanCodeItemsTest(unittest.TestCase):
    def test_arch_auditor_names_the_four_clean_code_areas(self):
        self.assertEqual(missing_items(read(ARCH_AUDITOR)), [])

    def test_reviewer_names_the_four_clean_code_areas(self):
        self.assertEqual(missing_items(read(REVIEWER)), [])

    def test_arch_auditor_output_has_the_linter_rule_line(self):
        self.assertEqual(missing_items(read(ARCH_AUDITOR), LINTER_LINE_ITEMS), [])

    def test_check_reports_a_removed_area(self):
        # Mutation check: a text without the magic-literal area must report exactly that area.
        text = "shortcut comment comment quality naming and function shape"
        self.assertEqual(missing_items(text), ["magic literal"])

    def test_check_reports_a_missing_linter_line(self):
        # Mutation check: a text without the linter-rule line must report the missing phrase.
        text = "linter rule enabled"
        self.assertEqual(missing_items(text, LINTER_LINE_ITEMS), ["missing rule"])


if __name__ == "__main__":
    unittest.main()
