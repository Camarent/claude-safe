"""The reviewer reruns a mutation FAIL on a clean tree and runs each mutant only in the job worktree the brief names; both rules sit in the mutation-check paragraph."""

import os
import unittest

REVIEWER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents", "reviewer", "rare-rules.md")
MUTATION_MARK = "Mutation checks (C3)"
RULES = [
    "A mutation FAIL names the exact command and the mutated line; run that same command a second time on a clean tree before you report FAIL",
    "Run the mutant only inside the job worktree path the brief names, never the main checkout, and quote that path in the report",
]


def rules_missing(text):
    """The RULES that the mutation-check paragraph of TEXT lacks; empty when it carries all of them."""
    paragraph = next((p for p in text.split("\n") if MUTATION_MARK in p), "")
    return [r for r in RULES if r not in paragraph]


class ReviewerMutationRuleTest(unittest.TestCase):
    def setUp(self):
        with open(REVIEWER, encoding="utf-8") as f:
            self.text = f.read()

    def test_rule_sits_in_the_mutation_check_paragraph(self):
        self.assertEqual(rules_missing(self.text), [])

    def test_a_copy_without_the_path_rule_reports_it(self):
        scratch = self.text.replace(RULES[1], "")
        self.assertEqual(rules_missing(scratch), [RULES[1]])


if __name__ == "__main__":
    unittest.main()
