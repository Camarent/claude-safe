"""No test file keeps an opt-in timing skip mark: every test runs unconditionally, with generous bounds or a fake clock."""

import glob
import os
import re
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
from pipeline.configuration.planning_testcmd import TIMING_GUARD_RE

SELF = os.path.abspath(__file__)  # this file names the pattern, so it is not scanned
# plan-checker fixtures: the file writes a timing mark into a fake repo as test input, it is no real test
ALLOWED_FIXTURES = {"test_plan_testline_rules.py"}


class NoTimingSkipsTest(unittest.TestCase):
    def test_no_test_file_holds_a_timing_skip_mark(self):
        hits = []
        for path in sorted(glob.glob(os.path.join(TESTS_DIR, "*.py"))):
            if os.path.abspath(path) == SELF or os.path.basename(path) in ALLOWED_FIXTURES:
                continue
            with open(path, encoding="utf-8") as f:
                if re.search(TIMING_GUARD_RE, f.read()):
                    hits.append(os.path.basename(path))
        self.assertEqual(hits, [], "opt-in timing skip marks found; make these tests run unconditionally")


if __name__ == "__main__":
    unittest.main()
