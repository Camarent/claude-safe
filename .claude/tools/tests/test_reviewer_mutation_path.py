"""The reviewer runs a mutant only inside the job worktree the brief names, and quotes that path in the report."""

import os
import unittest

REVIEWER_RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents", "reviewer", "rare-rules.md")
RULE = "Run the mutant only inside the job worktree path the brief names, never the main checkout, and quote that path in the report"


class ReviewerMutationPathTest(unittest.TestCase):
    def setUp(self):
        with open(REVIEWER_RULES, encoding="utf-8") as f:
            self.text = f.read()

    def test_mutant_runs_only_in_job_worktree_and_path_is_quoted(self):
        self.assertIn(RULE, self.text)

    def test_rule_sits_in_the_mutation_check_paragraph(self):
        paragraph = next(p for p in self.text.split("\n") if "Mutation checks (C3)" in p)
        self.assertIn(RULE, paragraph)


if __name__ == "__main__":
    unittest.main()
