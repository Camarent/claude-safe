"""`cs-plan task`: the Predicted paths and the Affected tests are derived by script (plan_derive); a task that shares a path gets its depends edge (plan_insert.link_new)."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_derive
from pipeline import plan_files as pf
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
TESTFILE = "agent-pipeline/tools/tests/test_plan_derive.py"
TEST_CMD = f"cs-qrun -- scripts/dev.sh pytest {TESTFILE}"
TASK2 = "task-2"


class DeriveBase(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # the derived paths are the tracked files of this repo
        for rel in ("lib/a.py", "lib/b.py", "lib/c.py", "scripts/dev.sh", TESTFILE, "tests/test_other.py"):
            Path(self.d, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.d, rel).write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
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

    def predicted(self, tid):
        return pf.paths_in(Path(self.d, ".work", "s", tid + ".md").read_text(encoding="utf-8"))

    def task_text(self, tid):
        return Path(self.d, ".work", "s", tid + ".md").read_text(encoding="utf-8")


class DerivedPaths(DeriveBase):
    def test_also_joins_paths_and_is_written(self):
        rc, _, _ = self.task(1, paths="lib/a.py", extra=["--also", "lib/b.py"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.predicted("task-1"), ["lib/a.py", "lib/b.py", TESTFILE])
        self.assertIn("Also: lib/b.py\n", self.task_text("task-1"))

    def test_marked_path_and_done_basename_dedup_to_the_marked_form(self):
        Path(self.d, "data.jsonl").write_text("{}\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        self.task(1, paths="data.jsonl (rows)", done="append rows to data.jsonl")
        self.assertIn("Predicted paths: data.jsonl (rows), " + TESTFILE + "\n", self.task_text("task-1"))

    def test_unmarked_duplicates_still_dedup(self):
        self.task(1, paths="lib/a.py", done="edit lib/a.py only")
        self.assertIn("Predicted paths: lib/a.py, " + TESTFILE + "\n", self.task_text("task-1"))

    def test_done_tracked_path_counts(self):
        self.task(1, done="edit lib/c.py only")
        self.assertIn("lib/c.py", self.predicted("task-1"))

    def test_done_unique_basename_counts(self):
        self.task(1, done="edit b.py only")
        self.assertIn("lib/b.py", self.predicted("task-1"))

    def test_done_untracked_path_with_extension_counts(self):
        Path(self.d, "lib", "new.py").write_text("x\n", encoding="utf-8")  # not added: untracked
        self.task(1, done="create lib/new.py")
        self.assertIn("lib/new.py", self.predicted("task-1"))

    def test_done_work_folder_ignored_symbol_and_route_do_not_count(self):
        Path(self.d, ".gitignore").write_text("*.log\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", ".gitignore"], check=True)
        Path(self.d, "lib", "ignored.log").write_text("x\n", encoding="utf-8")
        self.task(1, paths="lib/a.py", done="see .work/s/notes.md, lib/ignored.log, run cmd_task, GET /api/x.json")
        self.assertEqual(self.predicted("task-1"), ["lib/a.py", TESTFILE])

    def test_shared_basename_is_a_plan_error(self):
        rc, _, err = self.task(1, done="touch test_other.py")
        self.assertEqual(rc, 0)  # one tracked test_other.py is fine
        Path(self.d, "tests", "a.py").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        rc, _, err = self.task(2, done="touch a.py")
        self.assertNotEqual(rc, 0)
        self.assertIn("names 2 tracked files", err)

    def test_test_value_counts_only_test_files(self):
        self.task(1, done="ok", test=f"cs-qrun -- scripts/dev.sh pytest {TESTFILE}")
        self.assertEqual(self.predicted("task-1"), [TESTFILE])

    def test_nothing_named_is_a_plan_error(self):
        rc, _, err = self.task(1, done="no file here", test="cs-qrun -- scripts/dev.sh check")
        self.assertNotEqual(rc, 0)
        self.assertIn("--done or --test", err)


class DependsFromSharedPaths(DeriveBase):
    def test_sharing_task_gets_a_depends_edge_on_the_earlier_one(self):
        self.task(1, paths="lib/a.py")
        self.task(2, paths="lib/a.py")
        self.assertIn("Depends: task-1", self.task_text(TASK2))

    def test_rows_sharing_of_a_line_file_does_not(self):
        Path(self.d, "data.jsonl").write_text("{}\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        self.task(1, paths="data.jsonl (rows)")
        self.task(2, paths="data.jsonl (rows)", test="cs-qrun -- scripts/dev.sh pytest tests/test_other.py")
        self.assertNotIn("Depends:", self.task_text(TASK2))  # a shared (rows) file gets no edge

    def test_depends_on_a_sharing_task_is_accepted(self):
        self.task(1, paths="lib/a.py")
        rc, _, _ = self.task(2, paths="lib/a.py", extra=["--depends", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("Depends: task-1", self.task_text(TASK2))

    def test_batch_gives_the_same_result(self):
        self.task(1, paths="lib/a.py")
        spec = [{"id": 2, "title": "Do 2", "paths": "lib/a.py", "test": TEST_CMD, "done": "ok", "affected": "none"}]
        Path(self.d, "batch.json").write_text(json.dumps(spec), encoding="utf-8")
        rc, _, _ = self.p("batch", "--stage", "s", "--file", str(Path(self.d, "batch.json")))
        self.assertEqual(rc, 0)
        self.assertIn("Depends: task-1", self.task_text(TASK2))


class AffectedLineAndBeforePath(DeriveBase):
    def pin_importer(self):
        """A test file that names lib/a.py, so the computed Affected tests list is not empty."""
        Path(self.d, "agent-pipeline/tools/tests/test_imp.py").write_text("# pins a.py\n", encoding="utf-8")

    def test_affected_given_stays_beside_computed_and_none_adds_nothing(self):
        self.pin_importer()
        rc, _, _ = self.task(1, paths="lib/a.py")  # --affected none: the computed entry stays, "none" adds nothing
        self.assertEqual(rc, 0)
        self.assertIn("Affected tests: test_imp.py\n", self.task_text("task-1"))
        rc, _, _ = self.task(2, paths="lib/a.py", affected="tests/test_other.py")
        self.assertEqual(rc, 0)
        self.assertIn("Affected tests: tests/test_other.py,test_imp.py\n", self.task_text(TASK2))

    def test_affected_line_is_the_value_computed_from_derived_paths(self):
        self.pin_importer()
        self.task(1, paths="lib/a.py")
        expected = plan_derive.affected_value(SimpleNamespace(affected="none", dir=self.d), self.predicted("task-1"))
        self.assertEqual(expected, "test_imp.py")
        text = self.task_text("task-1")
        self.assertIn(f"Affected tests: {expected}\n", text)
        self.assertIn("Reply in 3 lines:", text)

    def test_before_gives_the_same_depends_as_add_task(self):
        other = "cs-qrun -- scripts/dev.sh pytest tests/test_other.py"
        self.task(1, paths="lib/a.py", test=other)
        self.task(2, paths="lib/b.py")  # shares no path with task-1: no edge
        self.task(3, paths="lib/a.py", test=other)  # the _add_task path: a sharing task gets a depends edge on task-1
        add = self.task_text("task-3")
        self.assertIn("Depends: task-1", add)
        self.p("stage-init", "--stage", "u", "--goal", "g", "--flags", FLAGS)
        self.p("task", "--stage", "u", "--id", "1", "--title", "Do 1", "--paths", "lib/a.py", "--test", other, "--done", "ok", "--affected", "none")
        self.p(
            "task",
            "--stage",
            "u",
            "--id",
            "2",
            "--title",
            "Do 2",
            "--paths",
            "lib/b.py",
            "--inputs",
            "lib/a.py",
            "--test",
            TEST_CMD,
            "--done",
            "ok",
            "--affected",
            "none",
        )
        rc, _, _ = self.p(
            "task", "--stage", "u", "--before", "2", "--title", "Do before", "--paths", "lib/a.py", "--test", other, "--done", "ok", "--affected", "none"
        )
        self.assertEqual(rc, 0)
        before = Path(self.d, ".work", "u", "task-2.md").read_text(encoding="utf-8")  # inserted ahead of task-2, which is renumbered to task-3
        self.assertIn("Depends: task-1", before)
