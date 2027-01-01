"""The guides for a feature prompt and a backlog entry: the example of the prompt guide follows its own template, the guide stays short, and the pages that tell someone to write one name it."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from repo_layout import pipeline_src

PIPELINE = Path(pipeline_src(__file__))
PROMPT_GUIDE = "practices/feature-prompt.md"
ENTRY_GUIDE = "practices/backlog-entry.md"
MAX_LINES = 120
PROMPT_POINTERS = ("ORCHESTRATOR.md", "practices/orch-pipeline.md", "skills/prepare-repo/SKILL.md")
ENTRY_POINTERS = ("ORCHESTRATOR.md", "practices/orch-pipeline.md", "practices/pipeline-dev.md", "agents/dev.md", "agents/fixer.md")


def read(rel: str) -> str:
    return (PIPELINE / rel).read_text(encoding="utf-8")


def sections(block: str) -> list[str]:
    """-> the `## ` headings of one fenced block, in order."""
    return re.findall(r"^## (.+)$", block, re.MULTILINE)


class WritingGuidesTest(unittest.TestCase):
    def test_the_example_has_every_section_of_the_template(self):
        template, example = re.findall(r"^```\n(.*?)^```", read(PROMPT_GUIDE), re.MULTILINE | re.DOTALL)
        self.assertIn("Done when", sections(template))
        self.assertEqual(sections(example), sections(template))

    def test_the_guides_stay_short(self):
        for rel in (PROMPT_GUIDE, ENTRY_GUIDE):
            self.assertLessEqual(len(read(rel).splitlines()), MAX_LINES, rel)

    def test_the_pages_that_ask_for_one_name_the_guide(self):
        for guide, pages in ((PROMPT_GUIDE, PROMPT_POINTERS), (ENTRY_GUIDE, ENTRY_POINTERS)):
            for page in pages:
                self.assertIn(guide, read(page), page)


if __name__ == "__main__":
    unittest.main()
