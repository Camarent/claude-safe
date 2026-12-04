"""Reviewer verdict words: the reviewer brief and the missing-verdict retry hint both name PASS, FAIL and ESCALATE."""

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, verdicts
from pipeline.configuration import REVIEWER

REVIEWER_WORDS = "PASS|FAIL|ESCALATE"


class ReviewerVerdictWord(unittest.TestCase):
    def test_reviewer_brief_names_the_three_words(self):
        a = SimpleNamespace(stage="later-batch-9/phases/01-01-gaps-denials-rounds")
        text = briefs.tail(a, "a1", "|".join(verdicts.ROLES[REVIEWER][0]))
        self.assertIn(f"its FIRST line `VERDICT: {REVIEWER_WORDS}`", text)

    def test_missing_verdict_retry_hint_names_the_three_words(self):
        note = verdicts.missing_note(REVIEWER, "no clear verdict")
        self.assertIn(f"`VERDICT: {REVIEWER_WORDS}`", note)


if __name__ == "__main__":
    unittest.main()
