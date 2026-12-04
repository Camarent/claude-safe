"""pipeline.audit_phases split: every name stays importable from audit_phases, the moved web and UI group is the same object in audit_web_phases, the phases re-exports are not copies, and each module stays under 500 lines."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases, audit_web_phases, phases, phases_test

PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
MAX_LINES = 500

# every name audit_phases exposed before the split (callers and tests import or patch these)
NAMES = (
    "block_args",
    "_is_test_path",
    "_is_code_path",
    "sec_path_hit",
    "_risky_hunk_line",
    "sec_diff_hit",
    "sec_audit_needed",
    "last_report",
    "FIX_CITE_NOTE",
    "fix_step",
    "audit_report_name",
    "save_audit_reply",
    "audit_dir_of",
    "_audit_effort_model",
    "_audit_step",
    "_audit_tool_phases",
    "reaudit_context_steps",
    "_fix_phases",
    "_first_audits",
    "_escalated_steps",
    "audit_verdict",
    "_scans_phase",
    "_pr_alerts_phase",
    "_audit_passes",
    "docs_overlap",
    "docs_beside_audits",
    "_small_fix",
    "audit_rounds",
    "_ux_shots_step",
    "_has_ux_block",
    "ui_e2e_finding",
    "audit_base",
    "_wb",
    "_audit_prompt",
    "gitx",
    "pr_mode",
    "read_text",
    "leads_for",
    "read_head",
)

# the web and UI group that moved to audit_web_phases
MOVED = ("_ux_shots_step", "_has_ux_block", "ui_e2e_finding")


class ReExportTest(unittest.TestCase):
    def test_every_name_importable_from_audit_phases(self):
        missing = [n for n in NAMES if not hasattr(audit_phases, n)]
        self.assertEqual(missing, [])

    def test_moved_names_are_the_same_objects(self):
        for name in MOVED:
            with self.subTest(name=name):
                self.assertIs(getattr(audit_phases, name), getattr(audit_web_phases, name))

    def test_phases_reexports_are_not_copies(self):
        # the web-test and docs helpers live in phases_test and phases; no duplicate in audit_phases
        for name in ("_web_test_id", "_split_fix_tasks", "_recorded_head", "_web_test_phases"):
            with self.subTest(name=name):
                self.assertIs(getattr(phases, name), getattr(phases_test, name))
        self.assertTrue(callable(phases._docs_links_note))
        self.assertFalse(hasattr(audit_phases, "_web_test_id"))
        self.assertFalse(hasattr(audit_phases, "_docs_links_note"))


class ModuleSizeTest(unittest.TestCase):
    def test_audit_modules_under_limit(self):
        for mod in ("audit_phases.py", "audit_web_phases.py"):
            with self.subTest(module=mod), open(os.path.join(PKG, mod), encoding="utf-8") as fh:
                self.assertLess(len(fh.read().splitlines()), MAX_LINES)
