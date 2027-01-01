"""A Test line with several quoted globs (`'*stem*.py'`) survives `cs-plan task` and `cs-plan check`: the stars stay in the task file, and each glob that matches a repo file passes `done-missing`."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_done_exist
from pipeline.configuration import DONE_MISSING_PREFIX
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
ALPHA = "tests/test_alpha_one.py"  # the file the first glob matches
BETA = "tests/test_beta_two.py"  # the file the second glob matches
GLOB_ALPHA = "'*test_alpha*.py'"  # a quoted glob: a star before and after the stem
GLOB_BETA = "'*test_beta*.py'"
TEST_LINE = f"cs-qrun -- scripts/dev.sh pytest {GLOB_ALPHA} {GLOB_BETA}"
TID = "task-1"


class MultiGlob(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # the derived paths are the tracked files of this repo
        for rel in ("lib/a.py", "scripts/dev.sh", ALPHA, BETA):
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

    def task_text(self):
        return Path(self.d, ".work", "s", TID + ".md").read_text(encoding="utf-8")

    def write_task(self):
        return self.p("task", "--stage", "s", "--id", "1", "--title", "Do 1", "--test", TEST_LINE, "--done", "ok", "--affected", "none", "--paths", "lib/a.py")

    def test_the_written_test_line_keeps_both_stars(self):
        rc, _, _ = self.write_task()
        self.assertEqual(rc, 0)
        self.assertIn(f"Test: {TEST_LINE}\n", self.task_text())

    def test_two_quoted_globs_pass_done_missing(self):
        self.write_task()
        rc, out, err = self.p("check", "--stage", "s")
        self.assertNotIn(DONE_MISSING_PREFIX, out + err)
        self.assertEqual(rc, 0)

    def test_check_fix_keeps_both_stars(self):
        self.write_task()
        self.p("check", "--stage", "s", "--fix")
        self.assertIn(f"Test: {TEST_LINE}\n", self.task_text())

    def test_a_glob_matching_no_file_is_still_reported(self):
        self.write_task()
        Path(self.d, ".work", "s", TID + ".md").write_text(self.task_text().replace(GLOB_BETA, "'*test_gamma*.py'"), encoding="utf-8")
        ents = [{"id": TID, "wave": 1, "depends": []}]
        out = plan_done_exist.check(os.path.join(self.d, ".work", "s"), TID, self.d, ents)
        self.assertEqual(len(out), 1)
        self.assertIn("*test_gamma*.py", out[0])
