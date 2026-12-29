"""orch retry --note: a note of RETRY_NOTE_MAX chars is accepted; a longer one is refused before any write (nothing appended to the log)."""

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, cli_orch_cmds, retry_note
from pipeline.configuration import RETRY_NOTE_MAX

NOTE_HEAD = "fix the import in agent-pipeline/tools/pipeline/cli_orch.py:523 "


class RetryNoteLimit(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        os.makedirs(f"{self.t}/.work/s/notes")
        with open(f"{self.t}/.work/s/task-1.md", "w", encoding="utf-8") as f:
            f.write("Test: true\n")
        with open(f"{self.t}/.work/s/orch.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "report", "task": "task-1", "id": "a1", "role": "dev", "verdict": "BLOCKED", "reason": "x"}) + "\n")

    def log_text(self):
        with open(f"{self.t}/.work/s/orch.jsonl", encoding="utf-8") as f:
            return f.read()

    def retry(self, note, note_file=""):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step="task-1", note=note, note_file=note_file, from_step="", addendum="")
        with (
            mock.patch.object(cli_orch_cmds, "refresh_job"),
            mock.patch.object(cli_orch_cmds, "reset_fix_chain"),
            mock.patch.object(cli_orch_cmds, "_blocked_dev_is_green", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cli_orch.cmd_reset(a)

    def test_note_of_500_chars_is_accepted(self):
        self.assertEqual(RETRY_NOTE_MAX, 500)
        before = self.log_text()
        note = NOTE_HEAD + "x" * (500 - len(NOTE_HEAD))
        self.assertEqual(len(note), 500)
        self.retry(note)
        self.assertNotEqual(self.log_text(), before)
        self.assertIn('"ev": "retry"', self.log_text())

    def test_note_of_501_chars_is_refused_and_nothing_appended(self):
        before = self.log_text()
        note = NOTE_HEAD + "x" * (501 - len(NOTE_HEAD))
        self.assertEqual(len(note), 501)
        with self.assertRaises(SystemExit) as cm:
            self.retry(note)
        self.assertTrue(str(cm.exception.code).startswith("note too long"))
        self.assertEqual(self.log_text(), before)

    def test_too_long_refusal_names_limit_path_rule_and_route(self):
        note = NOTE_HEAD + "x" * (501 - len(NOTE_HEAD))
        with self.assertRaises(SystemExit) as cm:
            self.retry(note)
        msg = str(cm.exception.code)
        self.assertIn(f"the limit is {RETRY_NOTE_MAX}", msg)
        self.assertIn("path[:line]", msg)
        self.assertIn("--note-file", msg)
        self.assertIn(".work/s/notes", msg)

    def test_no_path_refusal_names_limit_path_rule_and_route(self):
        msg = retry_note.refusal("make it pass", "")
        self.assertIn("names no file (path[:line])", msg)
        self.assertIn(f"at most {RETRY_NOTE_MAX} chars", msg)
        self.assertIn("--note-file", msg)
        self.assertIn(".work/<stage>/notes", msg)

    def write_note_file(self, name, text):
        with open(f"{self.t}/.work/s/notes/{name}", "w", encoding="utf-8") as f:
            f.write(text)
        return f".work/s/notes/{name}"

    def test_note_file_of_600_chars_is_accepted(self):
        text = NOTE_HEAD + "x" * (600 - len(NOTE_HEAD))
        self.assertEqual(len(text), 600)
        rel = self.write_note_file("long.md", text)
        self.retry("", note_file=rel)
        self.assertIn('"ev": "retry"', self.log_text())
        self.assertIn(rel, self.log_text())

    def test_note_file_outside_notes_folder_is_refused_and_nothing_appended(self):
        before = self.log_text()
        with open(f"{self.t}/.work/s/outside.md", "w", encoding="utf-8") as f:
            f.write(NOTE_HEAD)
        with self.assertRaises(SystemExit) as cm:
            self.retry("", note_file=".work/s/outside.md")
        self.assertTrue(str(cm.exception.code).startswith("orch: retry --note-file refused"))
        self.assertEqual(self.log_text(), before)

    def test_missing_note_file_is_refused_and_nothing_appended(self):
        before = self.log_text()
        with self.assertRaises(SystemExit) as cm:
            self.retry("", note_file=".work/s/notes/missing.md")
        self.assertTrue(str(cm.exception.code).startswith("orch: retry --note-file refused"))
        self.assertEqual(self.log_text(), before)

    def test_note_file_without_repo_path_is_refused_and_nothing_appended(self):
        before = self.log_text()
        rel = self.write_note_file("prose.md", "x" * 600)
        with self.assertRaises(SystemExit) as cm:
            self.retry("", note_file=rel)
        self.assertTrue(str(cm.exception.code).startswith("orch: retry note refused"))
        self.assertEqual(self.log_text(), before)


if __name__ == "__main__":
    unittest.main()
