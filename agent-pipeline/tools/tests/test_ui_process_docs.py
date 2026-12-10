import os
import re
import unittest

# Rule words of the UI process (planning.md step list, architect, ux-reviewer, web-tester).
RULE_WORDS = ["glossary", "journeys", "prototype", "rendered review", "sign-off"]
PLANNING = "agent-pipeline/practices/planning.md"
ARCHITECT = "agent-pipeline/agents/architect.md"
UX_REVIEWER = "agent-pipeline/agents/ux-reviewer.md"
WEB_TESTER = "agent-pipeline/agents/web-tester.md"
# The rule block of each doc: a regex that opens at its anchor heading or rule line and runs to the next heading.
RULE_BLOCKS = {
    PLANNING: r"^## UI and design jobs[^\n]*\n.*?(?=\n#|\Z)",
    ARCHITECT: r"^- UI or design goal:[^\n]*",
    UX_REVIEWER: r"^### 8\. Rendered review and glossary[^\n]*\n.*?(?=\n#|\Z)",
    WEB_TESTER: r"^### 8\. Journeys, prototype, rendered review[^\n]*\n.*?(?=\n#|\Z)",
}
# Files whose rule block must carry every rule word.
FULL_FILES = [PLANNING, ARCHITECT]
# Files whose rule block must carry "rendered review".
PAIR_FILES = [UX_REVIEWER, WEB_TESTER]


def find_root(start):
    """Walk up from START to the directory holding the planning doc (the project root)."""
    path = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(path, PLANNING)):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            raise FileNotFoundError(f"{PLANNING} not found above {start}")
        path = parent


def rule_block(text, anchor):
    """-> the rule block of TEXT found by ANCHOR, or '' when the anchor is absent."""
    m = re.search(anchor, text, re.MULTILINE | re.DOTALL)
    return m.group(0) if m else ""


def missing_words(text, words):
    low = text.lower()
    return [w for w in words if w not in low]


def check_text(rel, text):
    """Return problem strings for the rule block of REL in TEXT; empty when the rule holds."""
    block = rule_block(text, RULE_BLOCKS[rel])
    if not block:
        return [f"{rel}: rule section not found"]
    if rel in FULL_FILES:
        return [f"{rel}: missing word '{word}'" for word in missing_words(block, RULE_WORDS)]
    if "rendered review" in block.lower():
        return []
    return [f"{rel}: missing word 'rendered review'"]


def check_docs(root):
    """Return problem strings 'relpath: missing ...'; empty when every rule holds."""
    problems = []
    for rel in FULL_FILES + PAIR_FILES:
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            problems += check_text(rel, f.read())
    return problems


class UiProcessDocsTest(unittest.TestCase):
    def setUp(self):
        self.root = find_root(os.path.dirname(os.path.abspath(__file__)))

    def test_rule_sections_carry_the_rule_words(self):
        self.assertEqual([], check_docs(self.root))

    def test_rule_words_outside_the_rule_section_do_not_count(self):
        scratch = "## Other\n\nglossary journeys prototype rendered review sign-off\n\n## UI and design jobs (grounded process)\n\nNothing here.\n"
        problems = check_text(PLANNING, scratch)
        self.assertIn(f"{PLANNING}: missing word 'glossary'", problems)
        self.assertIn(f"{PLANNING}: missing word 'sign-off'", problems)

    def test_architect_rule_line_without_sign_off_fails(self):
        scratch = "- UI or design goal: the first task is the entity glossary; journeys before screens; one connected prototype; a rendered review closes the design.\n"
        self.assertEqual([f"{ARCHITECT}: missing word 'sign-off'"], check_text(ARCHITECT, scratch))

    def test_pair_rule_heading_removed_fails(self):
        scratch = "### 8. Journeys, prototype\n\nWalk the journeys screen by screen.\n"
        self.assertEqual([f"{WEB_TESTER}: rule section not found"], check_text(WEB_TESTER, scratch))

    def test_missing_rule_section_is_reported(self):
        self.assertEqual([f"{PLANNING}: rule section not found"], check_text(PLANNING, "# nothing here\n"))


if __name__ == "__main__":
    unittest.main()
