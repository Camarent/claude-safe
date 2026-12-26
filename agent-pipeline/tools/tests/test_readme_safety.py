"""README.md Safety section: each safety point it names is still there."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
README = REPO / "README.md"
SAFETY_HEADING = "## Safety"
# Words and flag names the Safety section must carry (task-9 C1).
SAFETY_NEEDLES = (
    "auto mode",
    "starts as root",
    "network",
    "read-write",
    "--with-gh-token",
    "--with-cloudflare-token",
    "scripts/pipeline_auto.py",
)
# Points the Safety section must keep (task-9 C1 and the decisions entry it replaced): tokens only by flag,
# auto mode only by the script, pinned images and tools.
SAFETY_POINTS = (
    "`--with-gh-token`",
    "`python3 -I scripts/pipeline_auto.py",
    "`FROM ...@sha256:`",
    "pinned in `agent-pipeline/EXTRA-TOOLS.md`",
)


def safety_body(text):
    """Return the text under the level-2 Safety heading, up to the next level-2 heading, or None."""
    match = re.search(r"^## Safety\s*$\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    return match.group(1) if match else None


class ReadmeSafetyTest(unittest.TestCase):
    def setUp(self):
        self.text = README.read_text()

    def test_safety_heading_present(self):
        self.assertIn(SAFETY_HEADING, self.text.splitlines())

    def test_safety_section_names_each_point(self):
        body = safety_body(self.text)
        if body is None:
            self.fail("README.md has no '## Safety' section")
        for needle in SAFETY_NEEDLES:
            self.assertIn(needle, body, f"Safety section does not name {needle}")

    def test_safety_section_keeps_each_point(self):
        body = safety_body(self.text)
        if body is None:
            self.fail("README.md has no '## Safety' section")
        for point in SAFETY_POINTS:
            self.assertIn(point, body, f"Safety section lost the point {point}")


if __name__ == "__main__":
    unittest.main()
