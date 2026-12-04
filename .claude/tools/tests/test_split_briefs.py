"""The briefs split (leads and notes groups): every name the old briefs module had stays importable from it, the moved helpers keep their behaviour, and no module of the split is 500 lines or more."""

import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import briefs
from pipeline.configuration import LEAD_SLICE_CHARS, LEAD_SLICE_CHARS_WITH_PATTERN

PIPELINE = os.path.join(TOOLS, "pipeline")
SPLIT_MODULES = ("briefs.py", "briefs_leads.py", "briefs_notes.py")

PUBLIC_AND_PRIVATE_NAMES = (
    "BASH_NOTE NAV tail UNVERIFIED_RULE serve_dir webtest_build_note head_note ux_flows_note webtest_prompt research_prompt "
    "extra_leads ENV_DRY_NO_CCN LEAD_RE _lead_lines PREDICTED_RE slice_chars _unique_leads _lead_body _fit_block lead_slices "
    "_led_files related_files _drop_stale_leads _search_leads leads_for read_head leads _where _lint_left docs_only _test_run_ids "
    "gate_output _review_base NO_CHECKOUT_NOTE DEV_SCOPE_NOTE WORKTREE_NOTE PATTERN_RE pattern_header_note TASK_GATES_NOTE "
    "BUILD_FIRST_NOTE gates_note DEV_FULL_GATE_NOTE DEV_TIMEOUT_NOTE dev_gate_note DEV_FORMAT_NOTE dev_format_note AFFECTED_DEV "
    "AFFECTED_REVIEW lead_note affected_note guidelines_note last_report_file lead_note_line rework_note _main_dirt_report "
    "db_start_note TOOLING_BLOCKED_NOTE COMPLEXITY_RE COMPLEXITY_NOTE DEVTOOLS_NOTE TOOL_OUTPUT_RE complexity_note DOCS_OWNER_NOTE "
    "DEV_CITE_NOTE LIZARD_NOTE CI_DRIFT_NOTE PUBLIC_WORDS_NOTE MUTATION_NOTE _mentions DOCS_EDIT_NOTE DOCS_READ_ONLY_NAMES "
    "DOCS_READ_ONLY_DIRS DOCS_TOKEN_RE _is_docs_path docs_written owns_docs stage_has_docs_task docs_owner_note mutation_note "
    "dev_notes prompt_for plan_fix_prompt testrun_on qualityrun_on"
)


class ReExports(unittest.TestCase):
    def test_every_old_name_is_importable_from_briefs(self):
        missing = [n for n in PUBLIC_AND_PRIVATE_NAMES.split() if not hasattr(briefs, n)]
        self.assertEqual(missing, [])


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
        self.assertNotIn("second line", out)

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


class LineCap(unittest.TestCase):
    def test_each_split_module_is_under_500_lines(self):
        for name in SPLIT_MODULES:
            with self.subTest(module=name), open(os.path.join(PIPELINE, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), 500)


if __name__ == "__main__":
    unittest.main()
