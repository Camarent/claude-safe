"""Pipeline docs must not describe checks the code no longer runs: no INDEX.md, docs-impact, docs-cite-final or Docs gate wording."""

import os
import re
import unittest

CLAUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
STALE = re.compile(r"INDEX\.md|docs-impact|docs_impact|docs_impact_gate|docs-cite-final|doc-cites|Docs gate|generated (docs )?index")


def read(rel):
    with open(os.path.join(CLAUDE, rel), encoding="utf-8") as f:
        return f.read()


class StaleCheckDocs(unittest.TestCase):
    def test_orchestrator_has_no_stale_check_wording(self):
        self.assertIsNone(STALE.search(read("ORCHESTRATOR.md")))

    def test_driver_runbook_has_no_stale_check_wording(self):
        self.assertIsNone(STALE.search(read(os.path.join("practices", "driver-runbook.md"))))

    def test_dev_rare_rules_has_no_stale_check_wording(self):
        self.assertIsNone(STALE.search(read(os.path.join("agents", "dev", "rare-rules.md"))))

    def test_planning_practice_has_no_stale_check_wording(self):
        self.assertIsNone(STALE.search(read(os.path.join("practices", "planning.md"))))

    def test_docs_writer_agent_has_no_stale_check_wording(self):
        self.assertIsNone(STALE.search(read(os.path.join("agents", "docs-writer.md"))))


if __name__ == "__main__":
    unittest.main()
