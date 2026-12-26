"""Architecture nits: the protected output patterns come from the name format constants and bind only inside the work folder; the cached-pass note is one constant; orch retry refuses --value without --field and changes nothing."""

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline import cli_orch, cli_orch_cmds, pr_checks, vibe_outputs, worktree_marks
from pipeline.configuration import ACCEPTANCE_TIMINGS_LOG, FIX_REPORT_NAME, OUTPUT_PROTECTED_RES, WORK_DIR, pr_gates

WS = "/ws"  # a workspace root for the output paths: the protection test is about the folder, not the real checkout
STEP = "task-26"


def _matches(name):
    return any(re.match(pattern, name) for pattern in OUTPUT_PROTECTED_RES)


class ProtectedOutputPatterns(unittest.TestCase):
    def test_fix_report_name_is_protected_by_its_format_constant(self):
        self.assertTrue(_matches(FIX_REPORT_NAME.format(ask_id="a1")))

    def test_acceptance_timings_log_is_protected_by_its_format_constant(self):
        self.assertTrue(_matches(ACCEPTANCE_TIMINGS_LOG.format(n=3)))

    def test_protected_name_in_work_folder_is_refused(self):
        self.assertTrue(vibe_outputs.protected_output(f"{WS}/{WORK_DIR}/s/{FIX_REPORT_NAME.format(ask_id='a1')}"))
        self.assertTrue(vibe_outputs.protected_output(f"{WS}/{WORK_DIR}/s/report-a1.md"))

    def test_fix_notes_file_under_docs_is_writable(self):
        real = f"{WS}/docs/fix-notes.md"
        self.assertFalse(vibe_outputs.protected_output(real))
        self.assertTrue(vibe_outputs.output_allowed(real, real, (real,)))


class SingleCachedNote(unittest.TestCase):
    def test_one_cached_note_constant_in_the_configuration_package(self):
        self.assertIs(testrun.CACHED_GREEN_NOTE, pr_gates.CACHED_GREEN_NOTE)
        self.assertIs(pr_checks.CACHED_GREEN_NOTE, pr_gates.CACHED_GREEN_NOTE)
        self.assertFalse(hasattr(pr_checks, "CACHED_GATE_NOTE"))


class RetryValueWithoutField(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        os.makedirs(f"{self.t}/.work/s")
        self.task = f"{self.t}/.work/s/{STEP}.md"
        with open(self.task, "w", encoding="utf-8") as f:
            f.write("Test: true\nDone: old done text\n")
        with open(f"{self.t}/.work/s/orch.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "report", "task": STEP, "id": "a1", "role": "dev", "verdict": "BLOCKED", "reason": "tests red"}) + "\n")

    def retry(self, value):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step=STEP, note="", from_step="", addendum="", field=[], value=list(value))
        with (
            mock.patch.object(cli_orch_cmds, "refresh_job"),
            mock.patch.object(cli_orch_cmds, "reset_fix_chain"),
            mock.patch.object(worktree_marks, "is_merged", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli_orch.cmd_reset(a)

    def test_value_without_field_exits_non_zero_and_changes_nothing(self):
        with open(self.task, encoding="utf-8") as f:
            before = f.read()
        with open(f"{self.t}/.work/s/orch.jsonl", encoding="utf-8") as f:
            events_before = f.read()
        with self.assertRaises(SystemExit) as cm:
            self.retry(["new done text"])
        self.assertNotEqual(cm.exception.code, 0)
        with open(self.task, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        with open(f"{self.t}/.work/s/orch.jsonl", encoding="utf-8") as f:
            self.assertEqual(f.read(), events_before)


if __name__ == "__main__":
    unittest.main()
