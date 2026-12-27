"""docs/modules/fixer.md has a 'Missed stops' section that names the two asks of the L16 report: audit-ui-e2e and the old-form merge step."""

import pathlib
import re
import unittest

FIXER_DOC = pathlib.Path(__file__).resolve().parents[3] / "docs" / "modules" / "fixer.md"
SECTION_HEAD = "## Missed stops"
ASKS = ("audit-ui-e2e", "old-form merge step")
NEXT_HEAD_RE = re.compile(r"^## ", re.MULTILINE)


def missed_stops_section(text):
    """-> the text of the 'Missed stops' section of TEXT (from its heading to the next level-2 heading or the end), or None when the section is absent."""
    start = text.find(SECTION_HEAD)
    if start < 0:
        return None
    nxt = NEXT_HEAD_RE.search(text, start + len(SECTION_HEAD))
    return text[start : nxt.start() if nxt else len(text)]


class MissedStopsSectionTest(unittest.TestCase):
    def setUp(self):
        self.text = FIXER_DOC.read_text(encoding="utf-8")

    def test_section_exists(self):
        self.assertIsNotNone(missed_stops_section(self.text), "docs/modules/fixer.md has no 'Missed stops' section")

    def test_section_names_both_asks(self):
        section = missed_stops_section(self.text) or ""
        for ask in ASKS:
            with self.subTest(ask=ask):
                self.assertIn(ask, section)


if __name__ == "__main__":
    unittest.main()
