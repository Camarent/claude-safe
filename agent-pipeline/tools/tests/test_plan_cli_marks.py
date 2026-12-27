"""cs-plan check output: each finding carries its level mark ([error] or [advisory]), errors print first, and a summary gives both counts (synthetic data only)."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan_check, plan_check_feature

LATE = "late-wave: task-3 is in wave 3; its depends and Predicted-path overlaps allow wave 2"
SIZE = "size: task-1: Goal names 4 warnings (> 3)"


class CheckMarksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="synthetic-check-marks-")
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        for name in ("request_problems", "ci_drift_warnings"):
            patcher = mock.patch.object(plan_check_feature, name, return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)

    def report(self, probs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli_plan_check.report_check(self.d, 4, probs)
        return code, out.getvalue().splitlines()

    def test_error_prints_first_then_advisory_with_summary(self):
        # the advisory comes first in the input: the output must still lead with the error
        code, lines = self.report([SIZE, LATE])
        self.assertEqual(lines, [f"[error] {LATE}", f"[advisory] {SIZE}", "SUMMARY: 1 error(s), 1 advisory"])
        self.assertEqual(code, 2)

    def test_advisory_only_exits_zero(self):
        code, lines = self.report([SIZE])
        self.assertEqual(lines, [f"[advisory] {SIZE}", "SUMMARY: 0 error(s), 1 advisory"])
        self.assertEqual(code, 0)

    def test_clean_check_prints_ok_without_summary(self):
        code, lines = self.report([])
        self.assertEqual(lines, ["OK 4 tasks"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
