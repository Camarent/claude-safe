"""cs-plan takes what architects type: a stage given as a path, a task without an id, a field by its header name."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_files
from pipeline.stagedir import typed_stage
from tests.support.tmpdirs import tracked_mkdtemp


class TypedStageTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "s"))

    def test_forms(self):
        d, work = self.d, os.path.join(self.d, ".work")
        for given, want in (
            ((d, "s"), (d, "s")),
            ((d, ".work/s"), (d, "s")),
            ((d, "./.work/s/"), (d, "s")),
            ((d, ".work/f/phases/01-x"), (d, "f/phases/01-x")),
            (("/other", f"{work}/s"), (d, "s")),
            ((work, "s"), (d, "s")),
            ((f"{work}/s", "s"), (d, "s")),
            ((f"{work}/s", ".work/s"), (d, "s")),
        ):
            with self.subTest(given=given):
                self.assertEqual(typed_stage(*given), want)

    def test_a_project_that_lies_in_a_work_folder_keeps_its_place(self):
        inner = os.path.join(self.d, ".work", "s", "project")
        os.makedirs(os.path.join(inner, ".work"))
        self.assertEqual(typed_stage(inner, "s"), (inner, "s"))
        self.assertEqual(typed_stage("/other", f"{inner}/.work/s"), (inner, "s"))

    def test_a_new_project_in_a_work_folder_is_told_by_its_repo_or_settings(self):
        for mark in (".git", "pipeline.json"):
            with self.subTest(mark=mark):
                inner = os.path.join(self.d, ".work", "demo", mark.strip("."))
                os.makedirs(inner)
                Path(inner, mark).write_text("{}", encoding="utf-8")
                self.assertEqual(typed_stage(inner, "s"), (inner, "s"))


class TypedCommandTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.plan("stage-init", "--stage", "s", "--goal", "g")

    def plan(self, command, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            rc = cli_plan.main([command, "--dir", self.d, *args])
        self.assertEqual(rc, 0, err.getvalue())
        return out.getvalue()

    def add(self, *args, stage="s"):
        return self.plan("task", "--stage", stage, "--title", "a parser", "--paths", "a.py", "--test", "true", "--done", "C1 it parses", *args)

    def test_a_task_without_id_gets_the_next_number(self):
        self.assertIn("added as task-1\n", self.add(stage=".work/s"))
        self.add("--id", "7", "--depends", "1")
        self.assertIn("added as task-8\n", self.add("--depends", "7"))
        self.assertEqual(sorted(p.name for p in Path(self.d, ".work", "s").glob("task-*.md")), ["task-1.md", "task-7.md", "task-8.md"])

    def test_edit_task_takes_header_names(self):
        self.add()
        self.plan("edit-task", "--stage", "s", "--id", "1", "--field", "Predicted paths", "--value", "b.py", "--field", "Turns", "--value", "9")
        text = Path(self.d, ".work", "s", "task-1.md").read_text(encoding="utf-8")
        self.assertIn("Predicted paths: b.py\n", text)
        self.assertIn("turns <= 9", text)

    def test_field_key(self):
        for name, key in (("Done:", "done"), ("affected tests", "affected"), ("No-change", "no_change"), ("covers", "covers"), ("nonsense", "nonsense")):
            with self.subTest(name=name):
                self.assertEqual(plan_files.field_key(name), key)
