"""finding_lines: the status fence of a report is no finding; a report without one reads as before. Recorded events without findings keep their stored marks."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import verdicts
from pipeline.configuration.status_marks import EVENT_MARKS_KEY, MARK_COUNTS, MARK_FINDINGS_ERROR, MARK_NIT_ONLY
from pipeline.report_marks import marks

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


class RecordedEventMarksTest(unittest.TestCase):
    """C6: a recorded event without findings keeps its stored marks when it is replayed."""

    def test_old_style_event_without_findings_keeps_its_stored_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report-r1.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("- tools/x.py:12 unsure name\nwrong 9, risky 9, nit 9\n")  # differs from the stored counts: the stored ones must win
            stored = {MARK_COUNTS: {"wrong": 1, "risky": 0, "nit": 2}, MARK_NIT_ONLY: False}
            m = marks({"ev": "report", "id": "r1", "verdict": "FAIL", "file": path, EVENT_MARKS_KEY: stored})
        self.assertEqual(m[MARK_COUNTS], {"wrong": 1, "risky": 0, "nit": 2})
        self.assertFalse(m[MARK_NIT_ONLY])
        self.assertEqual(m[MARK_FINDINGS_ERROR], "")  # no findings list: never a malformed one


if __name__ == "__main__":
    unittest.main()
