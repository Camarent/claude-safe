"""report(): a failing gate shows its FAIL line even when coverage warnings fill the end of the log."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check as fc

WARN = "no such table: coverage_schema"


class FinalCheckTailTests(unittest.TestCase):
    def test_failing_gate_report_shows_fail_line_not_only_warnings(self):
        out = "\n".join(["FAIL: test_x"] + ["step ok"] * 10 + [WARN] * 30)
        rep = fc.report([("make test", 1, 3, out)], gates={"make test": "tests"})
        self.assertIn("gate tests: FAILED (3s) make test", rep)
        self.assertIn("  FAIL: test_x", rep)
        self.assertNotIn(WARN, rep)


if __name__ == "__main__":
    unittest.main()
