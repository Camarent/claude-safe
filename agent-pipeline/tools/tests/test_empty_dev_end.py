"""retry --note accepts a path outside the task's Predicted paths (the scope is soft); a dev that ends with no report file is closed as BLOCKED with the no-report reason (pinned)."""

import argparse
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, cli_orch_cmds, cli_orch_verdicts, retry_note
from pipeline.configuration.step_texts import NO_REPORT_REASON
from pipeline.configuration.verdicts import BLOCKED, DEV

TASK = """# task-9: demo
Predicted paths: agent-pipeline/tools/pipeline/cli_orch.py, agent-pipeline/tools/tests/test_empty_dev_end.py
Done: C1: edit agent-pipeline/tools/pipeline/cli_orch.py only; do not edit scripts/release.sh
Test: cs-qrun -- scripts/dev.sh ptest agent-pipeline/tools/tests/test_empty_dev_end.py
"""


class OutOfScopeNoteAcceptedTest(unittest.TestCase):
    def test_path_outside_predicted_paths_is_accepted(self):
        self.assertEqual(retry_note.refusal("edit agent-pipeline/tools/pipeline/driver.py:10 replace X", TASK), "")

    def test_path_outside_predicted_paths_is_not_a_warning(self):
        self.assertEqual(retry_note.lint("edit agent-pipeline/tools/pipeline/driver.py:10 replace X", TASK), [])

    def test_path_named_negated_in_done_line_is_accepted(self):
        self.assertEqual(retry_note.refusal("edit scripts/release.sh:3 replace X", TASK), "")

    def test_predicted_path_is_accepted(self):
        self.assertEqual(retry_note.refusal("edit agent-pipeline/tools/pipeline/cli_orch.py:523 replace X", TASK), "")

    def test_task_file_is_no_refusal_target(self):
        task = os.path.join("/work", cli_orch.WORK_DIR, "s", "demo-step.md")
        self.assertEqual(retry_note.refusal(f"edit {cli_orch.WORK_DIR}/s/demo-step.md again", TASK, task), "")

    def test_cli_accepts_out_of_scope_note(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, cli_orch.WORK_DIR, "s")
            os.makedirs(folder)
            with open(os.path.join(folder, "task-9.md"), "w", encoding="utf-8") as f:
                f.write(TASK)
            a = argparse.Namespace(cmd="retry", stage="s", dir=d, step="task-9", note="edit agent-pipeline/tools/pipeline/driver.py:10 replace X")
            self.assertIsNone(cli_orch_cmds._lint_retry_note(a, os.path.join(d, "orch.jsonl")))  # no SystemExit: the note goes through


class DevEndWithoutReportTest(unittest.TestCase):
    def test_dev_with_no_report_and_no_commit_is_blocked_with_no_report_reason(self):
        self.assertEqual(cli_orch_verdicts.report_verdict({"role": DEV, "task": "demo-step"}, ""), (BLOCKED, NO_REPORT_REASON))


if __name__ == "__main__":
    unittest.main()
