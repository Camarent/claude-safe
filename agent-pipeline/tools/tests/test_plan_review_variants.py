"""The plan review asks, for every review kind, for each existing user-facing variant of a replaced or moved path to have a test."""

import os
import pathlib
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import plan_review as pr

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
AGENT_FILE = REPO_ROOT / "agent-pipeline" / "agents" / "plan-reviewer.md"
PRACTICE_FILE = REPO_ROOT / "agent-pipeline" / "practices" / "plan-review.md"


class VariantCheckTest(unittest.TestCase):
    def test_every_kind_with_ui_false_holds_the_check(self):
        for kind in pr.REVIEW_KINDS:
            with self.subTest(kind=kind, ui=False):
                text = pr.build_prompt(kind, "feat", "r.md", ui=False)
                self.assertIn(pr.VARIANT_CHECK, text)

    def test_every_kind_with_ui_true_holds_the_check(self):
        for kind in pr.REVIEW_KINDS:
            with self.subTest(kind=kind, ui=True):
                text = pr.build_prompt(kind, "feat", "r.md", ui=True)
                self.assertIn(pr.VARIANT_CHECK, text)

    def test_check_names_the_gap_form(self):
        self.assertIn("GAP: variant <name> of <path> has no test (<task or phase>)", pr.VARIANT_CHECK)

    def test_agent_file_carries_the_check(self):
        agent = AGENT_FILE.read_text(encoding="utf-8")
        self.assertIn("replaces an existing path", agent)
        self.assertIn("GAP: variant <name> of <path> has no test (<task or phase>)", agent)

    def test_practice_doc_describes_the_check(self):
        doc = PRACTICE_FILE.read_text(encoding="utf-8")
        self.assertIn("## Variant check", doc)
        self.assertIn("GAP: variant <name> of <path> has no test", doc)


if __name__ == "__main__":
    unittest.main()
