"""retry --note lint when every Predicted path is forbidden: a note naming a non-forbidden path passes; one naming only forbidden paths is refused."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import retry_note

ALL_FORBIDDEN_TASK = """# task-x: demo
Predicted paths: scripts/release.sh, scripts/publish.sh
Done: C1: do not edit scripts/release.sh or scripts/publish.sh
Test: cs-qrun -- scripts/dev.sh test test_retry_note_allowed_path.py
"""
NORMAL_TASK = """# task-y: demo
Predicted paths: .claude/tools/pipeline/cli_orch.py, .claude/tools/tests/test_retry_note_lint.py
Done: C1: edit .claude/tools/pipeline/cli_orch.py only
Test: cs-qrun -- scripts/dev.sh test test_retry_note_lint.py
"""


class RetryNoteAllowedPathTest(unittest.TestCase):
    def test_non_forbidden_path_passes_when_all_predicted_are_forbidden(self):
        note = "edit .claude/tools/pipeline/retry_note.py:10 replace X with Y"
        self.assertEqual(retry_note.refusal(note, ALL_FORBIDDEN_TASK), "")

    def test_note_naming_only_forbidden_paths_is_refused(self):
        msg = retry_note.refusal("edit scripts/release.sh:3 replace X", ALL_FORBIDDEN_TASK)
        self.assertIn("forbid", msg)

    def test_outside_predicted_message_states_the_rule(self):
        msg = retry_note.refusal("edit .claude/tools/pipeline/driver.py:10 replace X", NORMAL_TASK)
        self.assertIn("outside the task's Predicted paths", msg)
        self.assertIn("name a path the task may touch for the retry, not a forbidden one", msg)

    def test_predicted_path_still_passes_in_normal_task(self):
        note = "edit .claude/tools/pipeline/cli_orch.py:523 replace X with Y"
        self.assertEqual(retry_note.refusal(note, NORMAL_TASK), "")


if __name__ == "__main__":
    unittest.main()
