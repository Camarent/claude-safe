"""agent-pipeline/README.md: the five-minute section, one glossary entry per term, and the commands a newcomer runs."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
README = REPO / "agent-pipeline" / "README.md"
FIVE_MINUTES = "## The pipeline in five minutes"
GLOSSARY_TERMS = ("Stage", "Merge batch", "Lead", "Ask", "Gate", "Strata", "BLOCKED", "E1", "Escalation ladder")
REQUIRED_COMMANDS = ("cs-plan run", "/run-feature", "cs-wave run", "cs-orch")


def glossary_entry_missing(text, term):
    """True when the README has no entry that starts with the bold term."""
    return re.search(rf"^\*\*{re.escape(term)}\*\*:", text, flags=re.M) is None


def missing_commands(text):
    """Return the required commands that the README never names."""
    return [command for command in REQUIRED_COMMANDS if command not in text]


class PipelineReadmeTest(unittest.TestCase):
    def setUp(self):
        self.text = README.read_text()

    def test_five_minute_section_present(self):
        self.assertIn(FIVE_MINUTES, self.text)

    def test_required_commands_named(self):
        self.assertEqual(missing_commands(self.text), [], "agent-pipeline/README.md does not name every entry command")

    def test_each_glossary_term_has_its_own_entry(self):
        for term in GLOSSARY_TERMS:
            self.assertFalse(glossary_entry_missing(self.text, term), f"no glossary entry for {term}")

    def test_missing_glossary_entry_detected(self):
        # Mutation: without the BLOCKED entry the same check must report it.
        mutated = re.sub(r"^\*\*BLOCKED\*\*:.*$", "", self.text, flags=re.M)
        self.assertTrue(glossary_entry_missing(mutated, "BLOCKED"))


if __name__ == "__main__":
    unittest.main()
