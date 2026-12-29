"""fix_step brief: fix tasks and docs that move code cite it by symbol, never by file:line."""

import argparse
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan, audit_phases


class FixPlanCiteRuleTest(unittest.TestCase):
    def test_the_fix_plan_brief_tells_the_architect_to_cite_moved_code_by_symbol(self):
        a = argparse.Namespace(stage="s1", dir=".")
        with mock.patch.object(audit_fix_plan, "leads_for", return_value=""), mock.patch.object(audit_fix_plan, "read_head", return_value=""):
            st = audit_phases.fix_step(a, [{"id": "task-1", "wave": 1}], "fix-plan-test", ["r.md"], "it failed.", "k", "why")
        self.assertIn("Tasks and docs that move code cite it by symbol, never by file:line", st["prompt"])

    def test_the_fix_plan_brief_asks_for_depends_lines_and_no_wave_line(self):
        a = argparse.Namespace(stage="s1", dir=".")
        with mock.patch.object(audit_fix_plan, "leads_for", return_value=""), mock.patch.object(audit_fix_plan, "read_head", return_value=""):
            st = audit_phases.fix_step(a, [{"id": "task-1"}], "fix-plan-test", ["r.md"], "it failed.", "k", "why")
        self.assertIn("`Depends:` line naming the task ids it needs", st["prompt"])
        self.assertIn("`Depends: none` when it is independent", st["prompt"])
        self.assertNotIn("`wave", st["prompt"])


if __name__ == "__main__":
    unittest.main()
