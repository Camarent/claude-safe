"""pr-ready findings settings: the PROJECT_DEFAULTS keys checks_optional and findings_fix_rounds, and the check-run and code-scanning constants of pr_gates."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.configuration import PROJECT_DEFAULTS
from pipeline.configuration.pr_gates import (
    ALERTS_OFF_STATUS,
    ALERTS_PER_PAGE,
    CHECK_RED_CONCLUSIONS,
    CHECK_RUNS_PER_PAGE,
)


class FindingsSettingsTest(unittest.TestCase):
    def test_checks_optional_defaults_to_empty_list(self):
        self.assertEqual(PROJECT_DEFAULTS["checks_optional"], [])

    def test_findings_fix_rounds_defaults_to_two(self):
        self.assertEqual(PROJECT_DEFAULTS["findings_fix_rounds"], 2)

    def test_check_red_conclusions_are_the_not_passed_ones(self):
        self.assertEqual(
            CHECK_RED_CONCLUSIONS,
            ("FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"),
        )
        self.assertNotIn("SUCCESS", CHECK_RED_CONCLUSIONS)

    def test_page_sizes_and_alerts_off_statuses(self):
        self.assertEqual(CHECK_RUNS_PER_PAGE, 100)
        self.assertEqual(ALERTS_PER_PAGE, 100)
        self.assertEqual(ALERTS_OFF_STATUS, (403, 404))


if __name__ == "__main__":
    unittest.main()
