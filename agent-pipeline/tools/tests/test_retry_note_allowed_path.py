"""retry --note lint is soft: a note naming a path outside the Predicted paths, or one a Done line says not to edit, is accepted; a note naming no path is refused."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import retry_note

FORBIDDEN_NAMED_TASK = """# task-x: demo
Predicted paths: scripts/release.sh, scripts/publish.sh
Done: C1: do not edit scripts/release.sh or scripts/publish.sh
Test: cs-qrun -- scripts/dev.sh test test_retry_note_allowed_path.py
"""
NORMAL_TASK = """# task-y: demo
Predicted paths: agent-pipeline/tools/pipeline/cli_orch.py, agent-pipeline/tools/tests/test_retry_note_lint.py
Done: C1: edit agent-pipeline/tools/pipeline/cli_orch.py only
Test: cs-qrun -- scripts/dev.sh test test_retry_note_lint.py
"""


class RetryNoteAllowedPathTest(unittest.TestCase):
    def test_note_naming_a_path_the_done_line_forbids_is_accepted(self):
        self.assertEqual(retry_note.refusal("edit scripts/release.sh:3 replace X", FORBIDDEN_NAMED_TASK), "")

    def test_note_naming_only_outside_paths_is_accepted(self):
        self.assertEqual(retry_note.refusal("edit agent-pipeline/tools/pipeline/driver.py:10 replace X", NORMAL_TASK), "")

    def test_note_naming_no_path_is_refused(self):
        msg = retry_note.refusal("make it pass", NORMAL_TASK)
        self.assertIn("path[:line]", msg)

    def test_predicted_path_still_passes_in_normal_task(self):
        note = "edit agent-pipeline/tools/pipeline/cli_orch.py:523 replace X with Y"
        self.assertEqual(retry_note.refusal(note, NORMAL_TASK), "")


if __name__ == "__main__":
    unittest.main()
