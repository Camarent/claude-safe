"""The python guideline's Database bullet isolates by template copy or by emptying a shared database, not by a new database per test."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

GUIDELINE = "agent-pipeline/practices/guidelines/python.md"
# The rule is the bullet that opens with "Database:" (a list item line).
DATABASE_LINE = re.compile(r"^[ \t]*-[ \t]*Database:.*$", re.MULTILINE)
OLD_PHRASE = "scratch database per test"


def database_line(text):
    """-> the Database bullet line of TEXT, or '' when no line opens with it."""
    m = DATABASE_LINE.search(text)
    return m.group(0) if m else ""


def database_rule_holds(text):
    """True when the Database line names a template copy and emptying, and does not hold the old per-test phrase."""
    line = database_line(text)
    return "template" in line and "empty" in line and OLD_PHRASE not in line


class GuidelineDbIsolationTest(unittest.TestCase):
    def test_database_bullet_names_template_or_empty(self):
        text = (ROOT / GUIDELINE).read_text(encoding="utf-8")
        self.assertTrue(database_rule_holds(text), f"{GUIDELINE}: Database line is {database_line(text)!r}")

    def test_old_scratch_database_sentence_fails(self):
        old = "- Database: scratch database per test (in-memory SQLite or a temp schema), created in a fixture and dropped at teardown."
        self.assertFalse(database_rule_holds(old))

    def test_line_without_template_fails(self):
        scratch = "- Database: isolate by emptying one shared database; clean up also on failure."
        self.assertFalse(database_rule_holds(scratch))

    def test_line_without_empty_fails(self):
        scratch = "- Database: isolate by copying a migrated template database; clean up also on failure."
        self.assertFalse(database_rule_holds(scratch))

    def test_line_with_template_empty_and_old_phrase_fails(self):
        mixed = "- Database: copy a migrated template database, or empty one shared database; scratch database per test."
        self.assertFalse(database_rule_holds(mixed))

    def test_words_outside_the_bullet_do_not_count(self):
        scratch = "A template and an empty schema are fine.\n\nscratch database per test is the old way.\n"
        self.assertFalse(database_rule_holds(scratch))


if __name__ == "__main__":
    unittest.main()
