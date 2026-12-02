"""The reviewer reproduces a mutation FAIL on a clean tree: reviewer rare-rules.md names the exact command and the mutated line, and requires the rerun before FAIL."""

import os
import unittest

REVIEWER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents", "reviewer", "rare-rules.md")
RULE = "A mutation FAIL names the exact command and the mutated line; run that same command a second time on a clean tree before you report FAIL"


class ReviewerMutationRuleTest(unittest.TestCase):
    def setUp(self):
        with open(REVIEWER, encoding="utf-8") as f:
            self.text = f.read()

    def test_reviewer_names_command_and_line_and_reruns_on_clean_tree(self):
        self.assertIn(RULE, self.text)

    def test_rule_sits_in_the_mutation_check_paragraph(self):
        paragraph = next(p for p in self.text.split("\n") if "Mutation checks (C3)" in p)
        self.assertIn(RULE, paragraph)


if __name__ == "__main__":
    unittest.main()
