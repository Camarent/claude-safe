"""The plan review asks, for every review kind, for each existing user-facing variant of a replaced or moved path to have a test."""

import os
import pathlib
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
AGENT_FILE = REPO_ROOT / "agent-pipeline" / "agents" / "plan-reviewer.md"
PRACTICE_FILE = REPO_ROOT / "agent-pipeline" / "practices" / "plan-review.md"


class VariantCheckTest(unittest.TestCase):
    def test_agent_file_carries_the_check(self):
        agent = AGENT_FILE.read_text(encoding="utf-8")
        self.assertIn("Check 2 (every stage)", agent)
        self.assertIn("replaces an existing path", agent)
        self.assertIn("GAP: variant <name> of <path> has no test (<task or phase>)", agent)

    def test_practice_doc_describes_the_check(self):
        doc = PRACTICE_FILE.read_text(encoding="utf-8")
        self.assertIn("## Variant check", doc)
        self.assertIn("GAP: variant <name> of <path> has no test", doc)


if __name__ == "__main__":
    unittest.main()
