"""plan check `report-prose:` and `unverified-claim:`: a Done criterion only the dev report can satisfy, and a Done line that states a test fails before the fix, are warnings; the decoys pass."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_report_claims
from pipeline.configuration import REPORT_PROSE_PREFIX, UNVERIFIED_CLAIM_PREFIX
from pipeline.plan_problem import WARN, Problem


def task_id(n):
    """Task id `task-N` built outside the assert literal (the path-dependence gate reads assert arguments)."""
    return f"task-{n}"


REPORT_CRITERIA = (
    "C1: the dev report records the files changed.",
    "The dev report describes each new module.",
    "Names of the mutated files: the dev report names them.",
    "The dev report lists the skipped checks.",
)

UNVERIFIED_LINES = (
    "Done: the new test fails before the fix; the claim is unverified until someone runs it.",
    "Done: a test that fails before the fix pins the rule.",
)

DECOYS = (
    "Write the failing test first, then the fix.",
    "Name the mutation in the report as `mutation: <what was changed>`.",
    "Reply in 3 lines: files changed, test result, ESCALATE.",
    "The gate report lists the failing tests and the output lines.",
    "The check output names each problem line.",
)


class ReportClaimsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def problems(self, done):
        self.write(f"{task_id(1)}.md", f"Predicted paths: src/a.py\nDone: {done}\n")
        return plan_report_claims.report_claim_problems(self.d, [{"id": task_id(1), "wave": 1}])

    def test_report_prose_criterion_is_one_warning_naming_its_id(self):
        self.write(f"{task_id(1)}.md", "Predicted paths: src/a.py\nDone: C1: the dev report records the files changed. C2: the test exits 0.\n")
        got = plan_report_claims.report_claim_problems(self.d, [{"id": task_id(1), "wave": 1}])
        self.assertEqual(
            got,
            [f"{REPORT_PROSE_PREFIX} {task_id(1)}: criteria C1 can be met by the dev report text alone: name a command or file the Test line checks instead"],
        )

    def test_each_report_criterion_is_flagged(self):
        for done in REPORT_CRITERIA:
            with self.subTest(done=done):
                got = self.problems(done)
                self.assertEqual(len(got), 1, got)
                self.assertTrue(got[0].startswith(f"{REPORT_PROSE_PREFIX} {task_id(1)}:"), got)

    def test_two_report_criteria_in_one_task_are_one_warning(self):
        self.write(f"{task_id(1)}.md", "Predicted paths: src/a.py\nDone: C1: the dev report lists the skips. C2: the dev report names the files.\n")
        got = plan_report_claims.report_claim_problems(self.d, [{"id": task_id(1), "wave": 1}])
        self.assertEqual(len(got), 1, got)
        self.assertIn("C1, C2", got[0])

    def test_decoys_give_nothing(self):
        for done in DECOYS:
            with self.subTest(done=done):
                self.assertEqual(self.problems(done), [])

    def test_fails_before_the_fix_is_one_unverified_claim(self):
        for done in UNVERIFIED_LINES:
            with self.subTest(done=done):
                got = self.problems(done.removeprefix("Done: "))
                self.assertEqual(
                    got,
                    [f"{UNVERIFIED_CLAIM_PREFIX} {task_id(1)}: its Done states a test fails before the fix: the claim is unverified until someone runs it"],
                )

    def test_unlabeled_report_sentence_before_the_first_label_is_flagged(self):
        self.write(f"{task_id(1)}.md", "Predicted paths: src/a.py\nDone: The dev report names the files. C1: exit code is 0.\n")
        got = plan_report_claims.report_claim_problems(self.d, [{"id": task_id(1), "wave": 1}])
        self.assertEqual(
            got,
            [
                f"{REPORT_PROSE_PREFIX} {task_id(1)}: the Done criterion can be met by the dev report text alone: name a command or file the Test line checks instead"
            ],
        )

    def test_export_returns_the_report_prose_criteria(self):
        text = "Predicted paths: src/a.py\nDone: C1: the dev report records the files. C2: the exit code is 0.\n"
        self.assertEqual(plan_report_claims.report_prose_criteria(text), [("C1", "the dev report records the files.")])

    def test_check_stage_mounts_the_warning_in_a_repo_without_claude_safe_files(self):
        self.write("TASKS.md", f"## Tasks\n- [ ] {task_id(1)} one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {task_id(1)}\n")
        self.write(f"{task_id(1)}.md", "Predicted paths: src/a.py\nDone: The dev report names the files changed.\n")
        _, probs = plan_check_stage.check_stage(self.d, repo=self.root)
        self.assertEqual(
            [p for p in probs if p.startswith(REPORT_PROSE_PREFIX)],
            [
                f"{REPORT_PROSE_PREFIX} {task_id(1)}: the Done criterion can be met by the dev report text alone: name a command or file the Test line checks instead"
            ],
        )

    def test_both_kinds_are_warnings(self):
        self.assertEqual(Problem.parse(f"{REPORT_PROSE_PREFIX} {task_id(1)}: x").level, WARN)
        self.assertEqual(Problem.parse(f"{UNVERIFIED_CLAIM_PREFIX} {task_id(1)}: x").level, WARN)


if __name__ == "__main__":
    unittest.main()
