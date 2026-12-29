"""orch retry: --field/--value pairs edit the step's task file through the cs-plan edit-task path before any check or reset; the green check accepts a Test line that a cached pass of the same tree skipped, and refuses a task with no Test line or an unavailable job diff. Every test goes through cli_orch.cmd_reset, the real retry entry, in a repo that holds only the stage folder."""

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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline import cli_orch, cli_orch_cmds, worktree_marks
from pipeline.configuration import DONE, NO_DIFF_NOTE, RETRY_NOTE_RULE

STEP = "task-26"
DONE_TEXT = "new done text"
CACHED = testrun.CACHED_GREEN_NOTE.format(c="true", how="identical passed tree t1, record /r passed at 2026-01-01T00:00:00Z")


class RetryTaskEdit(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        os.makedirs(f"{self.t}/.work/s")
        self.task = f"{self.t}/.work/s/{STEP}.md"
        with open(self.task, "w", encoding="utf-8") as f:
            f.write("Test: true\nDone: old done text\nPredicted paths: hand/given.py\n")
        with open(f"{self.t}/.work/s/orch.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "report", "task": STEP, "id": "a1", "role": "dev", "verdict": "BLOCKED", "reason": "tests red"}) + "\n")

    def retry(self, step=STEP, field=(), value=(), **extra):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step=step, note="", from_step="", addendum="", field=list(field), value=list(value), **extra)
        out = io.StringIO()
        with (
            mock.patch.object(cli_orch_cmds, "refresh_job"),
            mock.patch.object(cli_orch_cmds, "reset_fix_chain"),
            mock.patch.object(worktree_marks, "is_merged", return_value=False),
            contextlib.redirect_stdout(out),
        ):
            cli_orch.cmd_reset(a)
        return json.loads(out.getvalue())

    def events(self):
        with open(f"{self.t}/.work/s/orch.jsonl", encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def task_text(self):
        with open(self.task, encoding="utf-8") as f:
            return f.read()

    # C1: the field/value pairs are applied by the retry itself, before the reset
    def test_field_value_pairs_edit_the_task_file_and_the_retry_runs(self):
        r = self.retry(field=["done"], value=[DONE_TEXT])
        self.assertIn(DONE_TEXT, self.task_text())
        self.assertEqual(r["recorded"], "retry")
        self.assertEqual(self.events()[-1]["ev"], "retry")

    def test_mismatched_pairs_exit_non_zero_and_change_nothing(self):
        before = self.task_text()
        with self.assertRaises(SystemExit) as cm:
            self.retry(field=["done", "title"], value=[DONE_TEXT])
        self.assertNotEqual(cm.exception.code, 0)
        self.assertEqual(self.task_text(), before)
        self.assertEqual([e["ev"] for e in self.events()], ["report"])

    def test_unknown_task_exits_non_zero_and_changes_nothing(self):
        for step in ("task-99", "merge-w1"):
            with self.subTest(step=step):
                with self.assertRaises(SystemExit) as cm:
                    self.retry(step=step, field=["done"], value=[DONE_TEXT])
                self.assertNotEqual(cm.exception.code, 0)
        self.assertNotIn(DONE_TEXT, self.task_text())
        self.assertEqual([e["ev"] for e in self.events()], ["report"])

    # C2: the rule the driver prints names the task-file options
    def test_retry_note_rule_names_the_field_and_value_options(self):
        self.assertIn("--field", RETRY_NOTE_RULE)
        self.assertIn("--value", RETRY_NOTE_RULE)

    # C3: a cached pass of the same tree is green; no Test line and no job diff are not
    def green_check(self, note):
        with (
            mock.patch.object(cli_orch_cmds, "_job_has_commits", return_value=True),
            mock.patch.object(testrun, "run", return_value=(DONE, note)),
            mock.patch.object(testrun, "workdir", return_value=self.t),
            mock.patch("audit.final_check.commands", return_value=[]),
        ):
            return self.retry()

    def test_cached_pass_of_the_same_tree_is_green_and_the_retry_is_recorded_done(self):
        r = self.green_check(f"1 Test line(s) green in {self.t}\n{CACHED}")
        self.assertEqual(r["recorded"], "done")
        self.assertEqual(self.events()[-1]["ev"], "report")

    def test_no_test_line_is_not_green(self):
        r = self.green_check(testrun.NO_TEST_NOTE)
        self.assertEqual(r["recorded"], "retry")

    def test_unavailable_job_diff_is_not_green(self):
        r = self.green_check(f"1 Test line(s) green in {self.t}\n{CACHED}\n{NO_DIFF_NOTE}")
        self.assertEqual(r["recorded"], "retry")

    def test_check_helper_returns_none_without_a_test_line(self):
        a = argparse.Namespace(stage="s", step=STEP, dir=self.t)
        with mock.patch.object(testrun, "run", return_value=(DONE, testrun.NO_TEST_NOTE)), mock.patch.object(testrun, "workdir", return_value=self.t):
            self.assertIsNone(cli_orch_cmds._checks_green(a))

    # C5: a repo with no claude-safe files (no pipeline.json, no scripts folder) works the same
    def test_works_in_a_repo_with_no_claude_safe_files(self):
        self.assertFalse(os.path.exists(os.path.join(self.t, "pipeline.json")))
        r = self.retry(field=["done"], value=[DONE_TEXT])
        self.assertIn(DONE_TEXT, self.task_text())
        self.assertEqual(r["recorded"], "retry")


if __name__ == "__main__":
    unittest.main()
