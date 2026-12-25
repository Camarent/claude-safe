"""`cs-plan task --mode` and `cs-plan edit-task --field mode` write the `Mode: <repo-path> <octal>` lines of task-N.md, read back by preflight.mode_lines; a value that is not one path and one octal mode is refused and leaves the task file unchanged."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_derive, plan_files, preflight
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
RUN = "tools/run.sh"
OTHER = "tools/other.sh"


class ModeField(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)

    def repo(self):
        d = tracked_mkdtemp()
        subprocess.run(["git", "-C", d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        Path(d, "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.assertEqual(self.p(d, "stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)[0], 0)
        return d

    def p(self, d, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", d])
        return rc, out.getvalue(), err.getvalue()

    def task_path(self, d):
        return Path(d, ".work", "s", "task-1.md")

    def task_text(self, d):
        return self.task_path(d).read_text(encoding="utf-8")

    def add_task(self, d, *extra):
        argv = ["task", "--stage", "s", "--id", "1", "--title", "Do it", "--paths", "b/y.js", "--test", "t", "--done", "ok", *extra]
        rc, _, err = self.p(d, *argv)
        self.assertEqual(rc, 0, err)

    def edit_mode(self, d, value):
        return self.p(d, "edit-task", "--stage", "s", "--id", "1", "--field", "mode", "--value", value)

    def test_task_mode_flags_write_one_line_each_and_parser_reads_them_back(self):
        d = self.repo()
        self.add_task(d, "--mode", f"{RUN} 755", "--mode", f"{OTHER} 644")
        self.assertEqual(preflight.mode_lines(self.task_text(d)), [(RUN, "755"), (OTHER, "644")])

    def test_edit_task_adds_mode_line_when_absent(self):
        d = self.repo()
        self.add_task(d)
        rc, _, err = self.edit_mode(d, f"{RUN} 755")
        self.assertEqual(rc, 0, err)
        self.assertEqual(preflight.mode_lines(self.task_text(d)), [(RUN, "755")])

    def test_edit_task_replaces_line_of_same_path_and_keeps_other_paths(self):
        d = self.repo()
        self.add_task(d, "--mode", f"{RUN} 755", "--mode", f"{OTHER} 644")
        rc, _, err = self.edit_mode(d, f"{RUN} 700")
        self.assertEqual(rc, 0, err)
        self.assertEqual(preflight.mode_lines(self.task_text(d)), [(RUN, "700"), (OTHER, "644")])

    def test_edit_task_mode_is_idempotent(self):
        d = self.repo()
        self.add_task(d)
        self.edit_mode(d, f"{RUN} 755")
        once = self.task_text(d)
        self.assertEqual(self.edit_mode(d, f"{RUN} 755")[0], 0)
        self.assertEqual(self.task_text(d), once)

    def test_invalid_mode_value_is_refused_and_task_unchanged(self):
        d = self.repo()
        self.add_task(d, "--mode", f"{RUN} 755")
        before = self.task_text(d)
        for bad in (RUN, f"{RUN} 999", f"{RUN} 755 extra", f"{RUN} 755\nMode: {OTHER} 644"):
            with self.subTest(value=bad):
                rc, _, err = self.edit_mode(d, bad)
                self.assertEqual(rc, 2, err)
                self.assertEqual(self.task_text(d), before)

    def test_invalid_mode_flag_on_task_writes_no_task_file(self):
        d = self.repo()
        rc, _, err = self.p(d, "task", "--stage", "s", "--id", "1", "--title", "Do it", "--paths", "b/y.js", "--test", "t", "--done", "ok", "--mode", "nope")
        self.assertEqual(rc, 2, err)
        self.assertFalse(self.task_path(d).exists())

    def test_task_without_mode_renders_byte_identical(self):
        entry = {"id": "task-1", "title": "Do it", "wave": 1, "depends": []}
        args = type("A", (), {"pattern": "", "affected": "", "test": "t", "done": "ok", "turns": 25})()
        self.assertEqual(
            plan_derive.render_task(entry, args, ["b/y.py"]),
            f"# task-1: Do it\nUI: no\nWave: W1\n\nPredicted paths: b/y.py\nPattern: b/y.py:1\n\nTest: {plan_files.with_qrun('t')}\nDone: ok\nturns <= 25\nReply in 3 lines: files changed, test result, ESCALATE.\n",
        )


if __name__ == "__main__":
    unittest.main()
