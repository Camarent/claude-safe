"""Docs of the honest-numbers stage: metrics fields, lead rules, deferred items. Reads the repo docs, no temp files."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from repo_layout import pipeline_src, repo_root

ROOT = repo_root(__file__)
PIPELINE_SRC = pipeline_src(__file__)


def read(rel, base=ROOT):
    with open(os.path.join(base, rel), encoding="utf-8") as f:
        return f.read()


class HonestNumbersDocsTest(unittest.TestCase):
    def test_metrics_fields_paragraph(self):
        text = read(os.path.join("practices", "orch-pipeline.md"), PIPELINE_SRC)
        self.assertIn("**`metrics.jsonl` fields**", text)
        for word in ("seconds_api", "whole session", "reason:", "LEAD-COST"):
            self.assertIn(word, text)

    def test_lead_rules_one_keyword_each(self):
        text = read("ORCHESTRATOR.md", PIPELINE_SRC)
        self.assertIn("## Lead session rules", text)
        for word in ("Watch rules", "cleared or compacted", "Notify on finish", "separate session"):
            self.assertIn(word, text)

    def test_deferred_bullets_in_readme(self):
        text = read("README.md")
        self.assertIn("Deferred (decided, not done):", text)
        self.assertIn("lp nav", text)
        self.assertIn("local-model gate judge", text)


if __name__ == "__main__":
    unittest.main()
