"""The agent prompts keep the backlog.md gap rules: fixer repair, reviewer evidence, dev review check, architect brief lint."""

import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[2] / "agents"

# (agent file, key phrase that must appear verbatim in it)
RULE_PHRASES = [
    ("fixer.md", "`cs-plan edit-task` (add the named path"),
    ("fixer.md", "`cs-plan amend --done-when`"),
    ("fixer.md", "`cs-plan replan`"),
    ("fixer.md", "needs-lead only for a replan the fixer cannot do"),
    ("reviewer.md", "without evidence is not valid"),
    ("dev.md", "check it with a command and report the check"),
    ("architect.md", "`wave-share:`"),
    ("architect.md", "`delete-split:`"),
    ("architect.md", "`full-gate:`"),
    ("architect.md", "`shell-syntax:`"),
    ("architect.md", "A deletion and the removal of its tests and docs belong to one task"),
    ("architect.md", "until the check exits 0 before the plan review and before the report"),
]


class PromptGapRulesTest(unittest.TestCase):
    def test_each_rule_phrase_is_in_its_agent_file(self):
        for name, phrase in RULE_PHRASES:
            with self.subTest(file=name, phrase=phrase):
                text = (AGENTS / name).read_text(encoding="utf-8")
                self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
