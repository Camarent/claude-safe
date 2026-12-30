"""Fixer settings and words: the agent name, the fix report folder and words, the metrics event, and the `fixer` project default."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import (
    EV_FIXER_RUN,
    FIX_CAUSES,
    FIX_REPORT_NAME,
    FIX_STATUSES,
    FIXER,
    FIXES_DIR,
    PROJECT_DEFAULTS,
)


class FixerConfigTest(unittest.TestCase):
    def test_agent_name_and_folder(self):
        self.assertEqual(FIXER, "fixer")
        self.assertEqual(FIXES_DIR, "fixes")

    def test_report_name_takes_ask_id(self):
        self.assertEqual(FIX_REPORT_NAME.format(ask_id="a2"), "fix-a2.md")

    def test_status_and_cause_words(self):
        self.assertEqual(FIX_STATUSES, ("fixed", "partial", "needs-lead", "needs-owner"))
        self.assertEqual(FIX_CAUSES, ("plan", "code", "pipeline", "environment", "flaky", "reviewer", "other"))

    def test_metrics_event_name(self):
        self.assertEqual(EV_FIXER_RUN, "fixer_run")

    def test_project_default_fixer_enabled_with_two_runs(self):
        self.assertEqual(PROJECT_DEFAULTS["fixer"], {"enabled": True, "max_runs": 2, "max_restarts": 2, "max_extra_attempts": 1})


if __name__ == "__main__":
    unittest.main()
