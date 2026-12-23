"""finding_lines: the status fence of a report is no finding; a report without one reads as before."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import verdicts

FENCED_REPORT = (
    "- tools/x.py:12 unsure name\n"
    "- tools/y.py:3 second finding\n"
    "\n"
    "```json status\n"
    '{"verdict": "FAIL", "counts": {"wrong": 1, "risky": 0, "nit": 0}}\n'
    "```\n"
    "VERDICT: FAIL\n"
)


class FindingLinesStatusFence(unittest.TestCase):
    def test_status_fence_lines_are_not_findings(self):
        lines = verdicts.finding_lines(FENCED_REPORT)
        self.assertEqual(lines, ["- tools/x.py:12 unsure name", "- tools/y.py:3 second finding"])
        self.assertFalse(any(ln.startswith("```") for ln in lines))
        self.assertFalse(any('"verdict"' in ln or '"counts"' in ln for ln in lines))

    def test_report_without_status_block_is_unchanged(self):
        text = "- tools/x.py:12 unsure name\n- tools/y.py:3 second finding\nVERDICT: FAIL\n"
        self.assertEqual(
            verdicts.finding_lines(text),
            ["- tools/x.py:12 unsure name", "- tools/y.py:3 second finding"],
        )


if __name__ == "__main__":
    unittest.main()
