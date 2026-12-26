"""BLOCKED retry hint: an agent step's suggested retry carries --note and names the role's verdict words; a merge step takes no note."""

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave_ask
from pipeline.configuration import RETRY_NOTE_FLAG, RETRY_NOTE_RULE

NOTE = RETRY_NOTE_FLAG.strip()
ARGS = SimpleNamespace(stage="s")


def _suggested(text):
    return [x for x in text.splitlines() if x.lstrip().startswith("suggested:")]


class BlockedRetryHintTest(unittest.TestCase):
    def test_dev_step_suggests_note_with_dev_verdicts(self):
        msg = "dev-a: dev answered ESCALATE twice"
        text = cli_wave_ask.ask_text(ARGS, msg)
        self.assertIn("suggested: `", text)
        self.assertIn(f"--step dev-a {NOTE}`", text)
        self.assertIn(RETRY_NOTE_RULE.format(verdicts="DONE|ESCALATE|BLOCKED"), text)

    def test_review_step_suggests_note_with_reviewer_verdicts(self):
        msg = "review-b: review failed 2 rounds; fix the cause, then `orch.py retry s --step review-b`"
        text = cli_wave_ask.ask_text(ARGS, msg)
        self.assertIn(f"--step review-b {NOTE}`", text)
        self.assertIn(RETRY_NOTE_RULE.format(verdicts="PASS|FAIL|ESCALATE"), text)

    def test_reviewer_step_name_suggests_reviewer_verdicts(self):
        text = cli_wave_ask.ask_text(ARGS, "review-t3: no verdict line")
        self.assertIn(f"--step review-t3 {NOTE}`", text)
        self.assertIn("verdict words: PASS|FAIL|ESCALATE", text)

    def test_merge_step_takes_no_note(self):
        text = cli_wave_ask.ask_text(ARGS, "merge-w1: FAIL but no conflict, read it.")
        suggested = _suggested(text)
        self.assertEqual(len(suggested), 1)
        self.assertTrue(suggested[0].endswith(" retry --step merge-w1`"), suggested[0])
        self.assertNotIn("note:", text)
        self.assertNotIn("--note", text)

    def test_no_step_takes_no_note(self):
        text = cli_wave_ask.ask_text(ARGS, "something stopped the stage")
        self.assertNotIn("--note", text)
        self.assertIn("run --stage s` after the fix", text)


if __name__ == "__main__":
    unittest.main()
