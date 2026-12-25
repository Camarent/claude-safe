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
NEGATION = re.compile(r"\b(never|not|don't)\b", re.IGNORECASE)
# The status block keys (`wrong`, `risky`, `nit`) are data the rule line lists, not a negation: they are stripped before NEGATION reads the text.
STATUS_KEYS = re.compile(r'"?\b(wrong|risky|nit)\b"?', re.IGNORECASE)
# The sentence after the verdict words ends at a full stop and a space or the line end; a `;` does not end it.
SENTENCE_END = re.compile(r"\.(\s|$)")


def verdict_scope(text, pattern):
    """-> the text NEGATION reads for the first line matching PATTERN: the line from its start to the verdict words (any earlier sentence of the line
    counts), then the verdict words' own sentence after them. A later sentence of the line (a status block sentence) does not count."""
    m = pattern.search(text)
    if not m:
        return ""
    line_end = text.find("\n", m.end(1))
    line_end = len(text) if line_end == -1 else line_end
    after = text[m.end(1) : line_end]
    end = SENTENCE_END.search(after)
    after = after[: end.start()] if end else after
    return text[text.rfind("\n", 0, m.start()) + 1 : m.start(1)] + " " + after


def rule_words(text, pattern):
    """-> the verdict words named by the first line matching PATTERN in TEXT, or '' when none matches."""
    m = pattern.search(text)
    return m.group(1) if m else ""


def names_the_three(text, pattern):
    """True when the matched rule line names exactly PASS, FAIL and ESCALATE, in that order, without a negation in verdict_scope."""
    return rule_words(text, pattern) == REVIEWER_WORDS and not NEGATION.search(STATUS_KEYS.sub("", verdict_scope(text, pattern)))


class ReviewerVerdictWord(unittest.TestCase):
    def test_reviewer_brief_names_the_three_words(self):
        a = SimpleNamespace(stage="backlog-batch-9/phases/01-01-gaps-denials-rounds")
        text = briefs.tail(a, "a1", "|".join(verdicts.ROLES[REVIEWER][0]))
        self.assertTrue(names_the_three(text, RULE_LINE), f"rule line is {rule_words(text, RULE_LINE)!r}, scope {verdict_scope(text, RULE_LINE)!r}")

    def test_missing_verdict_retry_hint_names_the_three_words(self):
        note = verdicts.missing_note(REVIEWER, "no clear verdict")
        self.assertTrue(names_the_three(note, RETRY_LINE), f"hint names {rule_words(note, RETRY_LINE)!r}")

    def test_rule_line_that_drops_escalate_fails(self):
        scratch = "its FIRST line `VERDICT: PASS|FAIL`, then reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_that_negates_the_verdict_word_fails(self):
        scratch = "never write its FIRST line `VERDICT: PASS|FAIL|ESCALATE`, reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_with_a_negation_in_an_earlier_sentence_fails(self):
        scratch = "Never write the report. Its FIRST line `VERDICT: PASS|FAIL|ESCALATE`, reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_with_a_negation_after_the_words_passes(self):
        scratch = "its FIRST line `VERDICT: PASS|FAIL|ESCALATE`; the status block counts wrong, risky and nit"
        self.assertTrue(names_the_three(scratch, RULE_LINE))

    def test_rule_line_with_a_negation_after_the_words_fails(self):
        scratch = "its FIRST line `VERDICT: PASS|FAIL|ESCALATE`; never write a second verdict line, the status block counts wrong, risky and nit"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_verdict_words_outside_the_rule_line_do_not_count(self):
        scratch = "Verdict words: PASS, FAIL, ESCALATE.\n\nits FIRST line `VERDICT: PASS`.\n"
        self.assertFalse(names_the_three(scratch, RULE_LINE))


if __name__ == "__main__":
    unittest.main()
