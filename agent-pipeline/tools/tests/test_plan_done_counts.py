"""plan_done_counts.check_done_counts: a Done line that asks for the same test count as before, with no number or commit hash, is a `done-counts:` error; a Done line that asks for one or N commits and does not name the stage branch is a `done-commits:` error. check_new_rules runs it. Only Done fields are read."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task, plan_done_counts
from pipeline.plan_problem import ERROR, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"


class DoneCountsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def task(self, body):
        Path(self.d, TID + ".md").write_text(f"# T\n{body}", encoding="utf-8")
        return plan_done_counts.check_done_counts(self.d, TID)

    def test_same_test_count_without_number_is_error(self):
        probs = self.task("Done: the test count is the same as before.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("done-counts:"))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_same_count_phrase_without_number_is_error(self):
        probs = self.task("Done: the suite reports the same test count as before the change.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("done-counts:"))

    def test_same_test_count_with_number_passes(self):
        self.assertEqual(self.task("Done: the suite reports 42 tests, the same test count as before.\n"), [])

    def test_labelled_criterion_digit_is_not_a_number(self):
        probs = self.task("Done: C1 the suite reports the same test count as before.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("done-counts:"))

    def test_same_test_count_with_commit_hash_passes(self):
        self.assertEqual(self.task("Done: same test count as before, see commit 3f9a2c1d.\n"), [])

    def test_one_commit_without_stage_branch_is_error(self):
        probs = self.task("Done: the work is one commit on the job branch.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("done-commits:"))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_n_commits_without_stage_branch_is_error(self):
        probs = self.task("Done: N commits, one per fix.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("done-commits:"))

    def test_one_commit_naming_stage_branch_passes(self):
        self.assertEqual(self.task("Done: one commit on the stage branch.\n"), [])

    def test_decoy_one_commit_in_goal_gives_no_finding(self):
        self.assertEqual(self.task("Goal: make one commit per fix.\nDone: the suite is green.\n"), [])

    def test_done_block_continuation_line_is_checked(self):
        probs = self.task("Done: C1 the suite is green.\nC2 the work is one commit.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("done-commits:"))

    def test_check_new_rules_reports_done_counts(self):
        Path(self.d, TID + ".md").write_text("# T\nDone: the test count is the same as before.\n", encoding="utf-8")
        probs = plan_check_task.check_new_rules(self.d, TID, self.d)
        self.assertTrue(any(p.startswith("done-counts:") for p in probs))


if __name__ == "__main__":
    unittest.main()
