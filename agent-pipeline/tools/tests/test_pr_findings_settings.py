"""pr-ready check-run behaviour that the checks_optional setting and the not-passed conclusions control: red() names the failed runs, and an optional name is never red."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.pr_checkruns import red


def _run(name, conclusion, status="COMPLETED"):
    return {"name": name, "status": status, "conclusion": conclusion}


class FindingsSettingsTest(unittest.TestCase):
    def test_failure_cancelled_timed_out_startup_and_action_required_are_red(self):
        runs = [_run(c, c) for c in ("FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED")]
        self.assertEqual(red(runs), ["FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"])

    def test_success_skipped_and_neutral_are_not_red(self):
        runs = [_run("a", "SUCCESS"), _run("b", "SKIPPED"), _run("c", "NEUTRAL")]
        self.assertEqual(red(runs), [])

    def test_name_in_checks_optional_is_not_red(self):
        runs = [_run("CodeQL", "FAILURE"), _run("build", "FAILURE")]
        self.assertEqual(red(runs, optional=["CodeQL"]), ["build"])


if __name__ == "__main__":
    unittest.main()
