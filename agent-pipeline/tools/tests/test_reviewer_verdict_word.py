"""Reviewer verdict words: the reviewer brief and the missing-verdict retry hint both name PASS, FAIL and ESCALATE."""

import os
import re
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs_text, verdicts
from pipeline.configuration import REVIEWER

REVIEWER_WORDS = "PASS|FAIL|ESCALATE"
# The reviewer rule is the line that names the verdict key of the report; its words are the verdict set.
RULE_LINE = re.compile(r"^.*\bthe key verdict \(([A-Z|]+)\).*$", re.MULTILINE)
# The retry hint carries the same set in its own sentence.
RETRY_LINE = re.compile(r"^.*\bverdict ([A-Z]+(?:\|[A-Z]+)+).*$", re.MULTILINE)
# A rule line that forbids the verdict line instead of asking for it does not count as naming the words.
NEGATION = re.compile(r"\b(never|not|don't)\b", re.IGNORECASE)
# The status block keys (`wrong`, `risky`, `nit`) are data the rule line lists, not a negation: they are stripped before NEGATION reads the text.
STATUS_KEYS = re.compile(r'"?\b(wrong|risky|nit)\b"?', re.IGNORECASE)
# The brief forbids a shell command for the input file, not the verdict words: stripped too.
OTHER_TOOL = "never with a shell command"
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
    return rule_words(text, pattern) == REVIEWER_WORDS and not NEGATION.search(STATUS_KEYS.sub("", verdict_scope(text, pattern).replace(OTHER_TOOL, "")))


class ReviewerVerdictWord(unittest.TestCase):
    def test_reviewer_brief_names_the_three_words(self):
        a = SimpleNamespace(stage="backlog-batch-9/phases/01-01-gaps-denials-rounds", dir=".")
        text = briefs_text.tail(a, "a1", "|".join(verdicts.ROLES[REVIEWER][0]))
        self.assertTrue(names_the_three(text, RULE_LINE), f"rule line is {rule_words(text, RULE_LINE)!r}, scope {verdict_scope(text, RULE_LINE)!r}")

    def test_missing_verdict_retry_hint_names_the_three_words(self):
        note = verdicts.missing_note(REVIEWER, "no clear verdict")
        self.assertTrue(names_the_three(note, RETRY_LINE), f"hint names {rule_words(note, RETRY_LINE)!r}")

    def test_rule_line_that_drops_escalate_fails(self):
        scratch = "its object with the key verdict (PASS|FAIL), then reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_that_negates_the_verdict_word_fails(self):
        scratch = "never write its object with the key verdict (PASS|FAIL|ESCALATE), reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_with_a_negation_in_an_earlier_sentence_fails(self):
        scratch = "Never write the report. Its object with the key verdict (PASS|FAIL|ESCALATE), reply with exactly: REPORT a1"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_rule_line_with_a_negation_after_the_words_passes(self):
        scratch = "its object with the key verdict (PASS|FAIL|ESCALATE); the status block counts wrong, risky and nit"
        self.assertTrue(names_the_three(scratch, RULE_LINE))

    def test_rule_line_with_a_negation_after_the_words_fails(self):
        scratch = "its object with the key verdict (PASS|FAIL|ESCALATE); never write a second verdict line, the status block counts wrong, risky and nit"
        self.assertFalse(names_the_three(scratch, RULE_LINE))

    def test_verdict_words_outside_the_rule_line_do_not_count(self):
        scratch = "Verdict words: PASS, FAIL, ESCALATE.\n\nits object with the key verdict (PASS).\n"
        self.assertFalse(names_the_three(scratch, RULE_LINE))


CLEAN_COUNTS = "wrong 0, risky 0, nit 0\n"
CLEAN_BLOCK = '```json status\n{"verdict": "DONE", "counts": {"wrong": 0, "risky": 0, "nit": 0}}\n```\n'
DEFECT_BLOCK = '```json status\n{"verdict": "DONE", "counts": {"wrong": 1, "risky": 0, "nit": 0}}\n```\n'
MALFORMED_BLOCK = '```json status\n{"verdict": "DONE", "counts": {"wrong": 0, "risky": 0, "nit": 0}, "findings": "x"}\n```\n'


class ReviewerDoneWord(unittest.TestCase):
    def v(self, text):
        return verdicts.verdict("reviewer", text)

    def test_done_with_zero_counts_passes_with_normalised_reason(self):
        word, reason = self.v(CLEAN_COUNTS + "notes: style only\nVERDICT: DONE")
        self.assertEqual(word, "PASS")
        self.assertIn("done_normalised", reason)

    def test_done_with_zero_counts_and_matching_block_passes(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "VERDICT: DONE\n" + CLEAN_BLOCK)[0], "PASS")

    def test_done_without_counts_line_stays_fail(self):
        self.assertEqual(self.v("notes: looked fine\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_nonzero_wrong_count_stays_fail(self):
        self.assertEqual(self.v("wrong 2, risky 0, nit 0\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_wrong_bullet_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "- wrong: missing check\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_cited_defect_bullet_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "- tools/x.py:3 unsafe call\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_defect_block_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "VERDICT: DONE\n" + DEFECT_BLOCK)[0], "FAIL")

    def test_done_with_escalate_line_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "ESCALATE: tools/x.py:12 subprocess\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_plan_error_line_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "PLAN-ERROR: task 3 names a missing file\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_spec_conflict_line_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "SPEC-CONFLICT: brief and spec differ\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_check_error_line_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "CHECK-ERROR: the harness check did not run\nVERDICT: DONE")[0], "FAIL")

    def test_done_with_malformed_findings_block_stays_fail(self):
        self.assertEqual(self.v(CLEAN_COUNTS + "VERDICT: DONE\n" + MALFORMED_BLOCK)[0], "FAIL")


if __name__ == "__main__":
    unittest.main()
