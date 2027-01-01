"""`plan.py task`: a task whose Predicted paths match a ui_paths glob sets the `ui` flag and `UI: yes` in TASKS.md, once."""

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
from pipeline.tasks import parse_flags
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
UI_YES = "UI: yes"


class UiFlagFromPaths(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        self.w = Path(self.d, ".work", "s")
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.p("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def tasks_text(self):
        return Path(self.w, "TASKS.md").read_text(encoding="utf-8")

    def add(self, n, paths):
        return self.p("task", "--stage", "s", "--id", str(n), "--title", f"Do {n}", "--paths", paths, "--test", "t", "--done", "ok")

    def before(self, n, paths):
        return self.p("task", "--stage", "s", "--before", str(n), "--title", "New", "--paths", paths, "--test", "t", "--done", "ok")

    def test_insert_with_ui_path_sets_flag_and_ui_yes(self):
        self.add(1, "a/x.js")
        self.before(1, "web/page.html")
        self.assertTrue(parse_flags(str(self.w / "TASKS.md"))["ui"])
        self.assertIn(UI_YES, self.tasks_text())

    def test_plain_add_with_ui_path_sets_flag(self):
        self.add(1, "web/page.tsx")
        self.assertTrue(parse_flags(str(self.w / "TASKS.md"))["ui"])

    def test_setting_twice_is_idempotent(self):
        self.add(1, "web/page.html")
        self.before(1, "web/other.css")
        txt = self.tasks_text()
        self.assertEqual(txt.count(UI_YES), 1)
        flags_line = next(line for line in txt.splitlines() if line.startswith("flags:"))
        self.assertEqual(flags_line.split().count("ui"), 1)

    def test_decoy_path_leaves_flag_off(self):
        self.add(1, "a/x.py")
        self.before(1, "docs/ui-notes.md")
        self.assertFalse(parse_flags(str(self.w / "TASKS.md"))["ui"])
        self.assertNotIn(UI_YES, self.tasks_text())

    def test_no_ui_opt_out_is_not_overridden(self):
        self.add(1, "a/x.py")
        tasks = self.w / "TASKS.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("flags: ", "flags: no-ui ", 1), encoding="utf-8")
        self.before(1, "web/page.html")
        self.assertFalse(parse_flags(str(tasks))["ui"])
        self.assertNotIn(UI_YES, self.tasks_text())


class NoE2eFlagToken(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.tasks = Path(self.d, "TASKS.md")

    def test_e2e_flag_is_on_by_default(self):
        self.tasks.write_text("# Stage\n\nflags: ui\n", encoding="utf-8")
        self.assertTrue(parse_flags(str(self.tasks))["e2e"])

    def test_no_e2e_token_turns_the_e2e_flag_off(self):
        self.tasks.write_text("# Stage\n\nflags: ui no-e2e\n", encoding="utf-8")
        self.assertFalse(parse_flags(str(self.tasks))["e2e"])
        self.assertTrue(parse_flags(str(self.tasks))["ui"])


if __name__ == "__main__":
    unittest.main()
