"""check_fix_step brief: a failing report older than the stage head asks for a rerun, not BLOCKED."""

import argparse
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan
from pipeline.configuration import PROJECT_DEFAULTS, STALE_REPORT_NOTE


class StaleReportBriefTest(unittest.TestCase):
    def test_the_brief_tells_the_architect_to_compare_heads_and_retry(self):
        a = argparse.Namespace(stage="s1", dir=".")
        with mock.patch.object(audit_fix_plan, "leads_for", return_value=""):
            st = audit_fix_plan.check_fix_step(a, dict(PROJECT_DEFAULTS), "fix-plan-test", [("final-test", "r.md")], "it failed.", "why")
        self.assertIn(STALE_REPORT_NOTE.format(retry="X").split("X")[0], st["prompt"])
        self.assertIn("retry s1 --step final-test", st["prompt"])
        self.assertIn("HEAD", st["prompt"])

    def test_a_phase_stage_retry_names_the_feature_not_the_phase_path(self):
        a = argparse.Namespace(stage="F/phases/05-one-entry", dir=".")
        with mock.patch.object(audit_fix_plan, "leads_for", return_value=""):
            st = audit_fix_plan.check_fix_step(a, dict(PROJECT_DEFAULTS), "fix-plan-test", [("final-test", "r.md")], "it failed.", "why")
        self.assertIn("retry F --step final-test", st["prompt"])
        self.assertNotIn("phases/05-one-entry --step", st["prompt"])


if __name__ == "__main__":
    unittest.main()
