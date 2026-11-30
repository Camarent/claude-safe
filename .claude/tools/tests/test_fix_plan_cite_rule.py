"""fix_step brief: fix tasks and docs that move code cite it by symbol, never by file:line."""

import argparse
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases


class FixPlanCiteRuleTest(unittest.TestCase):
    def test_the_fix_plan_brief_tells_the_architect_to_cite_moved_code_by_symbol(self):
        a = argparse.Namespace(stage="s1", dir=".")
        with mock.patch.object(audit_phases, "leads_for", return_value=""), mock.patch.object(audit_phases, "read_head", return_value=""):
            st = audit_phases.fix_step(a, [{"id": "task-1", "wave": 1}], "fix-plan-test", ["r.md"], "it failed.", "k", "why")
        self.assertIn("Tasks and docs that move code cite it by symbol, never by file:line", st["prompt"])


if __name__ == "__main__":
    unittest.main()
