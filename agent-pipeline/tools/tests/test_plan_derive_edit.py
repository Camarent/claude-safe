"""`cs-plan edit-task`: a change of Done, Test or Also derives Predicted paths and Affected tests again (plan_derive.recomputed_paths, recomputed_affected)."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from pipeline import plan_files as pf
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
TESTFILE = "agent-pipeline/tools/tests/test_plan_derive.py"
TEST_CMD = f"cs-qrun -- scripts/dev.sh pytest {TESTFILE}"
OTHER_TEST = "tests/test_other.py"
TASK2 = "task-2"


class EditBase(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # the derived paths are the tracked files of this repo
        for rel in ("lib/a.py", "lib/b.py", "lib/c.py", "scripts/dev.sh", TESTFILE, OTHER_TEST):
            Path(self.d, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.d, rel).write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        Path(self.d, "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.p("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def task(self, n, *, paths="", test=TEST_CMD, done="ok", affected="none", extra=()):
        argv = ["task", "--stage", "s", "--id", str(n), "--title", f"Do {n}", "--test", test, "--done", done, "--affected", affected, *extra]
        if paths:
            argv += ["--paths", paths]
        return self.p(*argv)

    def edit(self, n, *fields):
        """FIELDS are (field, value) pairs for edit-task."""
        argv = ["edit-task", "--stage", "s", "--id", str(n)]
        for k, v in fields:
            argv += ["--field", k, "--value", v]
        return self.p(*argv)

    def predicted(self, tid):
        return pf.paths_in(self.task_text(tid))

    def task_text(self, tid):
        return Path(self.d, ".work", "s", tid + ".md").read_text(encoding="utf-8")

    def write_text_of(self, tid, text):
        Path(self.d, ".work", "s", tid + ".md").write_text(text, encoding="utf-8")


class RecomputeOnEdit(EditBase):
    def test_done_edit_drops_a_file_nothing_else_names(self):
        self.task(1, done="touch lib/a.py and lib/b.py")
        self.assertIn("lib/b.py", self.predicted("task-1"))
        rc, _, _ = self.edit(1, ("done", "touch lib/a.py only"))
        self.assertEqual(rc, 0)
        self.assertEqual(self.predicted("task-1"), ["lib/a.py", TESTFILE])

    def test_done_edit_keeps_hand_given_paths_and_affected(self):
        self.task(1, paths="lib/c.py", affected=OTHER_TEST, done="touch lib/a.py")
        rc, _, _ = self.edit(1, ("done", "touch lib/b.py"))
        self.assertEqual(rc, 0)
        self.assertEqual(self.predicted("task-1"), ["lib/b.py", TESTFILE, "lib/c.py"])
        self.assertIn(f"Affected tests: {OTHER_TEST}\n", self.task_text("task-1"))

    def test_done_edit_keeps_the_rows_mark_of_a_named_line_file(self):
        Path(self.d, "data.jsonl").write_text("{}\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        self.task(1, paths="data.jsonl (rows)", done="append rows to lib/a.py")
        rc, _, _ = self.edit(1, ("done", "append rows to data.jsonl"))
        self.assertEqual(rc, 0)
        self.assertIn("Predicted paths: data.jsonl (rows), " + TESTFILE + "\n", self.task_text("task-1"))

    def test_old_format_file_without_derivation_keeps_its_paths(self):
        self.task(1, paths="lib/a.py")
        self.write_text_of("task-1", self.old_format_text())
        rc, _, _ = self.edit(1, ("done", "touch lib/b.py"))
        self.assertEqual(rc, 0)
        self.assertEqual(self.predicted("task-1"), ["lib/b.py", TESTFILE, "lib/c.py"])
        self.assertIn(f"Affected tests: {OTHER_TEST}\n", self.task_text("task-1"))

    def old_format_text(self):
        return f"# task-1: old\nUI: no\nWave: W1\nPredicted paths: lib/a.py, lib/c.py\nPattern: lib/a.py:1\nTest: {TEST_CMD}\nAffected tests: {OTHER_TEST}\nDone: touch lib/a.py\nturns <= 5\n"

    def test_also_edit_sets_the_line_when_the_file_has_none(self):
        self.task(1, paths="lib/a.py")
        rc, _, _ = self.edit(1, ("also", "lib/b.py"))
        self.assertEqual(rc, 0)
        self.assertIn("Also: lib/b.py\n", self.task_text("task-1"))
        self.assertIn("lib/b.py", self.predicted("task-1"))

    def test_paths_field_replaces_the_list_as_before(self):
        self.task(1, paths="lib/a.py", done="touch lib/b.py")
        rc, _, _ = self.edit(1, ("done", "touch lib/b.py"), ("paths", "lib/c.py"))
        self.assertEqual(rc, 0)
        self.assertEqual(self.predicted("task-1"), ["lib/c.py"])

    def test_recomputed_path_shared_in_the_wave_is_refused_and_file_unchanged(self):
        self.task(1, paths="lib/a.py")
        self.task(2, paths="lib/b.py", test=f"scripts/dev.sh pytest {OTHER_TEST}")
        before = self.task_text(TASK2)
        rc, _, err = self.edit(2, ("done", "touch lib/a.py"))
        self.assertNotEqual(rc, 0)
        self.assertIn("share paths", err)
        self.assertEqual(self.task_text(TASK2), before)

    def test_test_field_recomputes_paths_and_affected(self):
        self.task(1, paths="lib/a.py")
        rc, _, _ = self.edit(1, ("test", f"cs-qrun -- scripts/dev.sh pytest {OTHER_TEST}"))
        self.assertEqual(rc, 0)
        self.assertIn(OTHER_TEST, self.predicted("task-1"))
        self.assertNotIn(TESTFILE, self.predicted("task-1"))
        self.assertIn("Affected tests: none\n", self.task_text("task-1"))

    def test_second_test_value_lands_both_files_in_paths(self):
        self.task(1, paths="lib/a.py")
        rc, _, _ = self.edit(1, ("test", f"scripts/dev.sh pytest {OTHER_TEST}"), ("test", f"scripts/dev.sh pytest {TESTFILE}"))
        self.assertEqual(rc, 0)
        self.assertIn(OTHER_TEST, self.predicted("task-1"))
        self.assertIn(TESTFILE, self.predicted("task-1"))

    def test_orch_retry_path_reaches_the_same_recompute(self):
        self.task(1, paths="lib/a.py")
        rc = cli_plan.edit_task_fields("s", self.d, 1, ["done"], ["touch lib/b.py"])
        self.assertEqual(rc, 0)
        self.assertIn("lib/b.py", self.predicted("task-1"))

    def test_affected_field_replaces_the_line_with_no_recompute(self):
        self.task(1, paths="lib/a.py")
        before = self.predicted("task-1")
        rc, _, _ = self.edit(1, ("affected", OTHER_TEST))
        self.assertEqual(rc, 0)
        self.assertIn(f"Affected tests: {OTHER_TEST}\n", self.task_text("task-1"))
        self.assertEqual(self.predicted("task-1"), before)

    def test_wave_move_is_refused_when_it_shares_a_derived_path(self):
        self.task(1, paths="lib/a.py")
        self.task(2, paths="lib/b.py", test=f"scripts/dev.sh pytest {OTHER_TEST}")
        rc, _, _ = self.p("edit-task", "--stage", "s", "--id", "2", "--wave", "2")
        self.assertEqual(rc, 0)
        wave_of = {e["id"]: e["wave"] for e in pf.read_entries(Path(self.d, ".work", "s"))}
        self.assertEqual(wave_of[TASK2], 2)
        rc, _, _ = self.p("edit-task", "--stage", "s", "--id", "2", "--wave", "1")
        self.assertEqual(rc, 0)
        wave_of = {e["id"]: e["wave"] for e in pf.read_entries(Path(self.d, ".work", "s"))}
        self.assertEqual(wave_of[TASK2], 1)
        self.task(3, paths="lib/a.py", test=f"scripts/dev.sh pytest {OTHER_TEST}")
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "3", "--wave", "1")
        self.assertNotEqual(rc, 0)
        self.assertIn("rewave", err)
