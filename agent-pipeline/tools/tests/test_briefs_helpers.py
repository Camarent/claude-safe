"""briefs helpers moved out of the briefs split: slice caps, docs-only checks, lead and rework notes keep their behaviour on small fixtures."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs
from pipeline.configuration import LEAD_SLICE_CHARS, LEAD_SLICE_CHARS_WITH_PATTERN


class MovedHelpers(unittest.TestCase):
    def test_slice_chars_picks_the_smaller_cap_with_pattern_and_predicted_paths(self):
        text = "Pattern: a.py\nPredicted paths: b.py\n"
        self.assertEqual(briefs.slice_chars(text), LEAD_SLICE_CHARS_WITH_PATTERN)

    def test_slice_chars_picks_the_larger_cap_without_pattern(self):
        self.assertEqual(briefs.slice_chars("Predicted paths: b.py\n"), LEAD_SLICE_CHARS)

    def test_docs_only_true_for_a_doc_diff(self):
        diff = "diff --git a/docs/x.md b/docs/x.md\n--- a/docs/x.md\n+++ b/docs/x.md\n"
        self.assertTrue(briefs.docs_only(diff))

    def test_docs_only_false_for_code_diff_and_empty_diff(self):
        code = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
        self.assertFalse(briefs.docs_only(code))
        self.assertFalse(briefs.docs_only(""))

    def test_docs_written_lists_only_doc_paths_on_predicted_lines(self):
        text = "Predicted paths: docs/a.md, x.py\nGoal: g\n"
        self.assertEqual(briefs.docs_written(text), {"docs/a.md"})

    def test_owns_docs_only_when_every_predicted_path_is_a_doc(self):
        self.assertTrue(briefs.owns_docs("Predicted paths: docs/a.md\n"))
        self.assertFalse(briefs.owns_docs("Predicted paths: docs/a.md, x.py\n"))

    def test_lead_note_line_without_report_carries_the_note(self):
        self.assertEqual(briefs.lead_note_line("fix the import", None), "Lead note (read first): fix the import")

    def test_lead_note_line_with_report_points_at_the_file(self):
        out = briefs.lead_note_line("fix the import\nsecond line", "r/report.md")
        self.assertIn("r/report.md", out)
        self.assertIn("fix the import", out)
        self.assertIn("second line", out)

    def test_rework_note_without_file_is_empty(self):
        self.assertEqual(briefs.rework_note(None), "")

    def test_rework_note_pastes_the_findings(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rework.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("FINDING-ALPHA: wrong name\n")
            out = briefs.rework_note(path)
        self.assertIn("FINDING-ALPHA: wrong name", out)
        self.assertIn("Fix ALL of them in one pass", out)

    def test_rework_note_names_a_missing_file(self):
        out = briefs.rework_note("/nonexistent/rework-missing.md")
        self.assertIn("/nonexistent/rework-missing.md", out)


if __name__ == "__main__":
    unittest.main()
