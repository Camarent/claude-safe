"""Pipeline docs must not describe checks the code no longer runs: no INDEX.md, docs-impact, docs-cite-final or Docs gate wording."""

import os
import re
import unittest

CLAUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
STALE = re.compile(r"INDEX\.md|docs-impact|docs_impact|docs_impact_gate|docs-cite-final|doc-cites|Docs gate|generated (docs )?index|\"cite_check\": false")
# A negative check has no rule sentence: each named doc is scanned whole, and the decoy below proves the scan finds stale wording.
STALE_DOCS = [
    "ORCHESTRATOR.md",
    os.path.join("practices", "driver-runbook.md"),
    os.path.join("agents", "dev", "rare-rules.md"),
    os.path.join("practices", "planning.md"),
    os.path.join("agents", "docs-writer.md"),
    os.path.join("practices", "pipeline-dev.md"),
    os.path.join("practices", "pipeline-steps.md"),
]


def read(rel):
    with open(os.path.join(CLAUDE, rel), encoding="utf-8") as f:
        return f.read()


def stale_hits(text):
    """-> the stale check or gate names that TEXT still uses, in order."""
    return [m.group(0) for m in STALE.finditer(text)]


class StaleCheckDocs(unittest.TestCase):
    def test_pipeline_docs_have_no_stale_check_wording(self):
        for rel in STALE_DOCS:
            with self.subTest(file=rel):
                self.assertEqual([], stale_hits(read(rel)))

    def test_stale_wording_is_found_in_scratch_text(self):
        self.assertEqual(["INDEX.md", "Docs gate"], stale_hits("The planner checks INDEX.md and the Docs gate."))

    def test_generated_index_wording_is_found_in_scratch_text(self):
        self.assertEqual(["generated index"], stale_hits("The planner reads the generated index first."))


if __name__ == "__main__":
    unittest.main()
