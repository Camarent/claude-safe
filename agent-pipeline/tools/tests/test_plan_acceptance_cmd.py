"""`cs-plan acceptance --feature F --file P`: the Acceptance checklist of the feature plan is replaced by the lines of P; other lines are refused and the plan stays unchanged; a second run gives the same file; --help lists the command."""

import argparse
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from pipeline import plan_files as pf
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp


class PlanAcceptanceCmdTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "big goal")[0], 0)
        self.plan = pf.plan_path(argparse.Namespace(dir=self.d, feature="f"))
        self.src = os.path.join(self.d, "checklist.txt")

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def items(self):
        return pf.acceptance_items(self.read(self.plan))

    def run_file(self):
        return self.p("acceptance", "--feature", "f", "--file", self.src)

    def test_replaces_checklist_with_file_lines(self):
        self.write(self.src, "- cmd: true\n- eyes: looks right\n")
        rc, _, _ = self.run_file()
        self.assertEqual(rc, 0)
        self.assertEqual(self.items(), [("cmd:", "true"), ("eyes:", "looks right")])

    def test_refuses_other_line_and_keeps_plan(self):
        before = self.read(self.plan)
        self.write(self.src, "- cmd: true\n- do the thing\n")
        rc, _, err = self.run_file()
        self.assertEqual(rc, 2)
        self.assertIn("- do the thing", err)
        self.assertEqual(self.read(self.plan), before)

    def test_empty_file_is_refused_and_keeps_plan(self):
        before = self.read(self.plan)
        self.write(self.src, "\n  \n")
        rc, _, err = self.run_file()
        self.assertEqual(rc, 2)
        self.assertIn("no `- cmd:` or `- eyes:` line", err)
        self.assertEqual(self.read(self.plan), before)

    def test_second_run_gives_same_file(self):
        self.write(self.src, "- cmd: true\n- eyes: looks right\n")
        self.run_file()
        first = self.read(self.plan)
        self.assertEqual(self.run_file()[0], 0)
        self.assertEqual(self.read(self.plan), first)

    def test_lines_with_absolute_paths_and_quotes_arrive_unchanged(self):
        line = '- cmd: ls "/opt/data/my file.txt"'
        self.write(self.src, line + "\n")
        self.assertEqual(self.run_file()[0], 0)
        self.assertIn(line + "\n", self.read(self.plan))
        self.assertEqual(self.items(), [("cmd:", 'ls "/opt/data/my file.txt"')])

    def test_help_lists_command(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            cli_plan.main(["--help"])
        self.assertEqual(stop.exception.code, 0)
        self.assertRegex(out.getvalue(), r"\{[^}]*\bacceptance\b[^}]*\}")


if __name__ == "__main__":
    unittest.main()
