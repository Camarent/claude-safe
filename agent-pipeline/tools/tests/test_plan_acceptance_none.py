"""The empty acceptance checklist is written as one `- none: <reason>` line: `cs-plan acceptance` writes it, `check` accepts it; a bare `- none:` line with no reason stays refused."""

import argparse
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_rules_done
from pipeline import plan_files as pf
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

NONE_LINE = "- none: no end-state item applies to this docs-only change"
MISSING_CHECKLIST = "`## Acceptance checklist` is missing or empty"


class PlanAcceptanceNoneTest(unittest.TestCase):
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

    def run_file(self):
        return self.p("acceptance", "--feature", "f", "--file", self.src)

    def test_writes_none_line_under_checklist_heading(self):
        self.write(self.src, NONE_LINE + "\n")
        self.assertEqual(self.run_file()[0], 0)
        self.assertEqual(pf.checklist_items(self.read(self.plan)), [NONE_LINE])

    def test_check_accepts_none_line_as_non_empty(self):
        self.write(self.src, NONE_LINE + "\n")
        self.run_file()
        _, out, _ = self.p("check", "--feature", "f")
        self.assertNotIn(MISSING_CHECKLIST, out)
        self.assertEqual(plan_rules_done.acceptance_problems(self.read(self.plan)), [])

    def test_check_still_reports_empty_checklist(self):
        _, out, _ = self.p("check", "--feature", "f")
        self.assertIn(MISSING_CHECKLIST, out)

    def test_none_line_with_reason_only_is_not_a_problem(self):
        self.assertEqual(plan_rules_done.acceptance_problems(f"## Acceptance checklist\n{NONE_LINE}\n"), [])

    def test_bare_none_line_is_refused_and_keeps_plan(self):
        before = self.read(self.plan)
        self.write(self.src, "- none:\n")
        rc, _, err = self.run_file()
        self.assertEqual(rc, 2)
        self.assertIn("must be the only line and give a reason", err)
        self.assertEqual(self.read(self.plan), before)

    def test_bare_none_line_in_plan_is_a_check_problem(self):
        probs = plan_rules_done.acceptance_problems("## Acceptance checklist\n- none:\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("needs a reason", probs[0])

    def test_none_line_mixed_with_cmd_is_refused(self):
        before = self.read(self.plan)
        self.write(self.src, NONE_LINE + "\n- cmd: true\n")
        rc, _, _ = self.run_file()
        self.assertEqual(rc, 2)
        self.assertEqual(self.read(self.plan), before)

    def test_none_line_mixed_with_cmd_is_a_check_problem(self):
        probs = plan_rules_done.acceptance_problems(f"## Acceptance checklist\n{NONE_LINE}\n- cmd: true\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("must be the only checklist line", probs[0])


if __name__ == "__main__":
    unittest.main()
