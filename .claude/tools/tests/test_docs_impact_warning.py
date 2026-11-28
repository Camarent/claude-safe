"""docs-impact is a plan warning: cs-plan check stays OK, and the final-docs brief sends the docs writer to fix each line it prints."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases, plan_check
from pipeline.configuration import tool_cmd
from pipeline.plan_problem import WARN, Problem

DOCS_IMPACT_LINE = "docs-impact: task-3: docs/modules/x.md cites a.py which the task changes, but docs/modules/x.md is not in its Predicted paths"


class DocsImpactWarningTest(unittest.TestCase):
    def test_docs_impact_is_a_warning_kind(self):
        self.assertEqual(Problem.parse(DOCS_IMPACT_LINE).level, WARN)

    def test_errors_of_drops_docs_impact(self):
        self.assertEqual(plan_check.errors_of([DOCS_IMPACT_LINE, "ci-drift: x"]), ["ci-drift: x"])

    def test_final_docs_brief_runs_plan_check_and_fixes_docs_impact(self):
        with tempfile.TemporaryDirectory() as root:
            text = phases._docs_step(SimpleNamespace(stage="s1", dir=root), {})["prompt"]
        self.assertIn(f"`{tool_cmd('plan.py')} check --stage s1`", text)
        self.assertIn("fix every `docs-impact:` line it prints", text)


if __name__ == "__main__":
    unittest.main()
