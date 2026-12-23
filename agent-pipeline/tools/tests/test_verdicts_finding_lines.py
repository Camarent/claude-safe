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


class NitItemsSection(unittest.TestCase):
    def test_nit_after_criteria_bullets_without_heading_is_kept(self):
        text = "- criteria one\n- criteria two\nnit: b.py:3 wrong name\n"
        self.assertEqual(
            verdicts.nit_items(text),
            ["criteria one", "criteria two", "nit: b.py:3 wrong name"],
        )

    def test_section_ends_at_non_item_line_after_items(self):
        text = "Findings:\n1. nit: a.py:7 unused import\n\nScope checked:\n- read a.py\n"
        self.assertEqual(verdicts.nit_items(text), ["nit: a.py:7 unused import"])

    def test_bold_heading_with_unbulleted_nit_and_criteria_bullet_gives_two_items(self):
        text = "**Findings:** \nnit: c.py:9 wrong name\n- criteria bullet\n"
        self.assertEqual(
            verdicts.nit_items(text),
            ["nit: c.py:9 wrong name", "criteria bullet"],
        )


if __name__ == "__main__":
    unittest.main()
