"""The no-skip rule for opt-in tests is written into the python guideline and the dev/architect briefs."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

RULE_FILES = [
    "agent-pipeline/practices/guidelines/python.md",
    "agent-pipeline/agents/dev/rare-rules.md",  # the opt-in rule moved here from dev.md (size cap)
    "agent-pipeline/agents/architect.md",
]
# The rule is the line that opens with "Opt-in tests" (a bullet or a plain paragraph line).
RULE_LINE = re.compile(r"^[ \t]*-?[ \t]*Opt-in tests\b.*$", re.MULTILINE)
NEGATION = re.compile(r"\b(never|wrong)\b", re.IGNORECASE)


def rule_line(text):
    """-> the opt-in rule line of TEXT, or '' when no line opens with it."""
    m = RULE_LINE.search(text)
    return m.group(0) if m else ""


def rule_holds(text):
    """True when the opt-in rule line says deselect and forbids skipif in the same line."""
    line = rule_line(text)
    return "deselect" in line and "skipif" in line and NEGATION.search(line) is not None


class SkipRuleDocsTest(unittest.TestCase):
    def test_rule_line_says_deselect_and_never_skipif(self):
        for rel in RULE_FILES:
            with self.subTest(file=rel):
                text = (ROOT / rel).read_text(encoding="utf-8")
                self.assertTrue(rule_holds(text), f"{rel}: rule line is {rule_line(text)!r}")

    def test_rule_that_allows_pytest_skip_fails(self):
        scratch = "Opt-in tests: use pytest.skip when the browser is missing; skipif is fine."
        self.assertFalse(rule_holds(scratch))

    def test_rule_line_without_negation_fails(self):
        scratch = "- Opt-in tests: a registered marker the conftest deselects; skipif is also fine."
        self.assertFalse(rule_holds(scratch))

    def test_words_outside_the_rule_line_do_not_count(self):
        scratch = "Use a marker the conftest deselects.\n\nskipif is wrong here.\n"
        self.assertFalse(rule_holds(scratch))


if __name__ == "__main__":
    unittest.main()
