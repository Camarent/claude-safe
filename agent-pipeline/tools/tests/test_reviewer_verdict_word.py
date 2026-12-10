"""Reviewer verdict words: the reviewer brief and the missing-verdict retry hint both name PASS, FAIL and ESCALATE."""

import os
import re
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, verdicts
from pipeline.configuration import REVIEWER

REVIEWER_WORDS = "PASS|FAIL|ESCALATE"
# The reviewer rule is the line that asks for the first line `VERDICT: <words>`; its words are the verdict set.
RULE_LINE = re.compile(r"^.*\bFIRST line `VERDICT: ([A-Z|]+)`.*$", re.MULTILINE)
# The retry hint carries the same set in its own sentence.
RETRY_LINE = re.compile(r"^.*`VERDICT: ([A-Z|]+)`.*$", re.MULTILINE)
# A rule line that forbids the verdict line instead of asking for it does not count as naming the words.
NEGATION = re.compile(r"\b(never|not|don't|wrong)\b", re.IGNORECASE)


def rule_line(text, pattern):
    """-> the whole first line matching PATTERN in TEXT, or '' when none matches."""
    m = pattern.search(text)
    return m.group(0) if m else ""


def rule_words(text, pattern):
    """-> the verdict words named by the first line matching PATTERN in TEXT, or '' when none matches."""
    m = pattern.search(text)
    return m.group(1) if m else ""


def names_the_three(text, pattern):
    """True when the matched rule line names exactly PASS, FAIL and ESCALATE, in that order, without a negation."""
    return rule_words(text, pattern) == REVIEWER_WORDS and not NEGATION.search(rule_line(text, pattern))


class ReviewerVerdictWord(unittest.TestCase):
    def test_reviewer_brief_names_the_three_words(self):
        a = SimpleNamespace(stage="later-batch-9/phases/01-01-gaps-denials-rounds")
        text = briefs.tail(a, "a1", "|".join(verdicts.ROLES[REVIEWER][0]))
        self.assertTrue(names_the_three(text, RULE_LINE), f"rule line is {rule_words(text, RULE_LINE)!r}")

    def test_missing_verdict_retry_hint_names_the_three_words(self):
        note = verdicts.missing_note(REVIEWER, "no clear verdict")
        self.assertTrue(names_the_three(note, RETRY_LINE), f"hint names {rule_words(note, RETRY_LINE)!r}")

    def test_rule_line_that_drops_escalate_fails(self):
        scratch = "its FIRST line `VERDICT: PASS|FAIL`, then reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_that_negates_the_verdict_word_fails(self):
        scratch = "never write its FIRST line `VERDICT: PASS|FAIL|ESCALATE`, reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_verdict_words_outside_the_rule_line_do_not_count(self):
        scratch = "Verdict words: PASS, FAIL, ESCALATE.\n\nits FIRST line `VERDICT: PASS`.\n"
        self.assertFalse(names_the_three(scratch, RULE_LINE))


if __name__ == "__main__":
    unittest.main()
