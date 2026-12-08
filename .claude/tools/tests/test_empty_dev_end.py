"""retry --note refuses a path outside the task's Predicted paths or forbidden by its Done/Test lines (C1); a dev that ends with no report file is closed as BLOCKED with the no-report reason (C2, pinned)."""

import argparse
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, cli_orch_verdicts, retry_note
from pipeline.configuration.verdicts import BLOCKED, DEV, NO_REPORT_REASON

TASK = """# task-9: demo
Predicted paths: .claude/tools/pipeline/cli_orch.py, .claude/tools/tests/test_empty_dev_end.py
Done: C1: edit .claude/tools/pipeline/cli_orch.py only; do not edit scripts/release.sh
Test: cs-qrun -- scripts/dev.sh ptest .claude/tools/tests/test_empty_dev_end.py
"""


class OutOfScopeNoteRefusedTest(unittest.TestCase):
    def test_path_outside_predicted_paths_is_refused(self):
        msg = retry_note.refusal("edit .claude/tools/pipeline/driver.py:10 replace X", TASK)
        self.assertIn("outside the task's Predicted paths", msg)

    def test_path_outside_predicted_paths_is_not_a_warning(self):
        self.assertEqual(retry_note.lint("edit .claude/tools/pipeline/driver.py:10 replace X", TASK), [])

    def test_path_forbidden_by_done_line_is_refused(self):
        msg = retry_note.refusal("edit scripts/release.sh:3 replace X", TASK)
        self.assertIn("forbid", msg)

    def test_predicted_path_is_accepted(self):
        self.assertEqual(retry_note.refusal("edit .claude/tools/pipeline/cli_orch.py:523 replace X", TASK), "")

    def test_task_file_is_no_refusal_target(self):
        task = os.path.join("/work", cli_orch.WORK_DIR, "s", "demo-step.md")
        self.assertEqual(retry_note.refusal(f"edit {cli_orch.WORK_DIR}/s/demo-step.md again", TASK, task), "")

    def test_cli_exits_on_out_of_scope_note(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, cli_orch.WORK_DIR, "s")
            os.makedirs(folder)
            with open(os.path.join(folder, "task-9.md"), "w", encoding="utf-8") as f:
                f.write(TASK)
            a = argparse.Namespace(cmd="retry", stage="s", dir=d, step="task-9", note="edit .claude/tools/pipeline/driver.py:10 replace X")
            with self.assertRaises(SystemExit) as cm:
                cli_orch._lint_retry_note(a, os.path.join(d, "orch.jsonl"))
            self.assertIn("outside the task's Predicted paths", str(cm.exception.code))


class DevEndWithoutReportTest(unittest.TestCase):
    def test_dev_with_no_report_and_no_commit_is_blocked_with_no_report_reason(self):
        self.assertEqual(cli_orch_verdicts._report_verdict({"role": DEV, "task": "demo-step"}, ""), (BLOCKED, NO_REPORT_REASON))


if __name__ == "__main__":
    unittest.main()
