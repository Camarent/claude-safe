"""`cs-plan task` no longer takes --wave (also not as a batch `wave` key): every such form refuses, names --depends and writes nothing."""

import argparse
import io
import json
import os
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_check_stage, plan_files, plan_syntax
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"


class WaveVariantsRemovedTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        self.stage = os.path.join(self.d, ".work", "s")
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.p("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = cli_plan.main([*argv, "--dir", self.d])
            except SystemExit as exit_:  # argparse refuses a bad argument with exit 2 (the CLI exit code)
                rc = exit_.code if isinstance(exit_.code, int) else 2
        return rc, out.getvalue(), err.getvalue()

    def task_argv(self, n, *extra, before=None):
        head = ["task", "--stage", "s", "--id", str(n)] if before is None else ["task", "--stage", "s", "--before", str(before)]
        return [*head, "--title", f"Do {n}", "--paths", f"lib/{n}.py", "--test", "echo ok", "--done", "ok", *extra]

    def snapshot(self):
        out = {}
        for root, _, files in os.walk(self.stage):
            for name in files:
                path = os.path.join(root, name)
                out[os.path.relpath(path, self.stage)] = Path(path).read_bytes()
        return out

    def assert_refused_without_writing(self, argv):
        before = self.snapshot()
        rc, _, err = self.p(*argv)
        self.assertEqual(rc, 2, err)
        self.assertIn("--depends", err)
        self.assertEqual(self.snapshot(), before)

    def test_c1_task_with_wave_is_refused_and_writes_nothing(self):
        self.assert_refused_without_writing(self.task_argv(1, "--wave", "1"))
        self.assertFalse(os.path.exists(os.path.join(self.stage, "task-1.md")))

    def test_c2_task_before_with_wave_is_refused_and_writes_nothing(self):
        self.assertEqual(self.p(*self.task_argv(1))[0], 0)
        self.assert_refused_without_writing(self.task_argv(2, "--wave", "1", before=1))

    def test_c3_batch_entry_with_wave_key_adds_no_task(self):
        spec = [
            {"id": 1, "title": "Do 1", "paths": "lib/1.py", "test": "echo ok", "done": "ok"},
            {"id": 2, "title": "Do 2", "paths": "lib/2.py", "test": "echo ok", "done": "ok", "wave": 1},
        ]
        Path(self.d, "batch.json").write_text(json.dumps(spec), encoding="utf-8")
        self.assert_refused_without_writing(["batch", "--stage", "s", "--file", str(Path(self.d, "batch.json"))])
        self.assertFalse(os.path.exists(os.path.join(self.stage, "task-1.md")))

    def test_c4_task_without_the_option_still_adds_the_task(self):
        rc, _, err = self.p(*self.task_argv(1))
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.stage, "task-1.md")))

    def test_c5_usage_and_docstring_offer_no_wave_for_task(self):
        parser = cli_plan.build()
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        self.assertNotIn("--wave", sub.choices["task"].format_help())
        usage_task_lines = [line for line in plan_syntax.usage_text(parser).splitlines() if " task " in line]
        self.assertEqual(len(usage_task_lines), 1)
        self.assertNotIn("--wave", usage_task_lines[0])
        doc_task_blocks = [chunk for chunk in (cli_plan.__doc__ or "").split("cs-plan ")[1:] if chunk.startswith("task ")]
        self.assertEqual(len(doc_task_blocks), 2)  # the task entry and the --before entry
        for block in doc_task_blocks:
            self.assertNotIn("--wave", block)

    def test_c6_edit_task_wave_is_refused_and_writes_nothing(self):
        self.assertEqual(self.p(*self.task_argv(1))[0], 0)
        self.assert_refused_without_writing(["edit-task", "--stage", "s", "--id", "1", "--wave", "1"])
        self.assert_refused_without_writing(["edit-task", "--stage", "s", "--id", "1", "--wave", "1", "--field", "done", "--value", "x"])
        self.assert_refused_without_writing(["edit-task", "--stage", "s", "--id", "1", "--wave", "1", "--depends", "2"])

    def test_c7_edit_task_without_a_change_names_field_and_depends(self):
        self.assertEqual(self.p(*self.task_argv(1))[0], 0)
        before = self.snapshot()
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "1")
        self.assertNotEqual(rc, 0)
        self.assertIn("--field", err)
        self.assertIn("--depends", err)
        self.assertNotIn("--wave", err)
        self.assertEqual(self.snapshot(), before)

    def test_c9_rewave_removed_exits_2_with_and_without_id_and_writes_nothing(self):
        self.assertEqual(self.p(*self.task_argv(1))[0], 0)
        before = self.snapshot()
        for argv in (["rewave", "--stage", "s"], ["rewave", "--stage", "s", "--id", "1"]):
            rc, _, err = self.p(*argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn("removed", err)
            self.assertIn("--depends", err)
            self.assertEqual(self.snapshot(), before)

    def test_c8_edit_task_help_and_docstring_offer_no_wave(self):
        parser = cli_plan.build()
        sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        self.assertNotIn("--wave", sub.choices["edit-task"].format_help())
        self.assertNotIn("edit-task --stage S --id N --wave", cli_plan.__doc__ or "")

    def test_c10_done_naming_a_file_another_task_lists_is_no_wave_share(self):
        Path(self.d, "lib").mkdir(exist_ok=True)
        Path(self.d, "lib", "shared.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True)
        rc, _, err = self.p(
            "task", "--stage", "s", "--id", "1", "--title", "Do 1", "--paths", "lib/shared.py", "--test", "echo ok", "--done", "C1 the constant is set"
        )
        self.assertEqual(rc, 0, err)
        rc, _, err = self.p("task", "--stage", "s", "--id", "2", "--title", "Do 2", "--paths", "lib/two.py", "--test", "echo ok", "--done", "C1 two.py is new")
        self.assertEqual(rc, 0, err)
        # `task` derives a named file into Predicted paths, so the Done naming lib/shared.py is written into task-2.md afterwards
        task2 = Path(self.stage, "task-2.md")
        task2.write_text(re.sub(r"(?m)^Done: .*$", "Done: C1 lib/shared.py gains a docstring", task2.read_text(encoding="utf-8")), encoding="utf-8")
        entries = {e["id"]: e for e in plan_files.read_entries(self.stage)}
        self.assertNotIn("wave", entries["task-2"])  # no wave key: the order is the depends (the old wave-share shape is gone)
        self.assertNotIn("lib/shared.py", plan_files.paths_in(task2.read_text(encoding="utf-8")))  # task-2 names the file without listing it
        probs = plan_check_stage.check_stage(self.stage, self.d)[1]
        self.assertEqual([p for p in probs if p.startswith("wave-share:")], [])


if __name__ == "__main__":
    unittest.main()
