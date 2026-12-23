"""testrun.py stays under the 500-line limit: the selection helpers and the empty-test reader live in their own pipeline modules."""

import unittest
from pathlib import Path

TESTRUN = Path(__file__).resolve().parents[1] / "testrun.py"
LINE_LIMIT = 500


class TestrunSplitTest(unittest.TestCase):
    def test_testrun_stays_under_line_limit(self):
        lines = TESTRUN.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), LINE_LIMIT)
