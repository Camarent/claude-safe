"""`Inputs:` of a task may name a path that an earlier task makes (its `Outputs:`) when the reader lists that task in Depends:; the same path without the Depends link is still an error. `cs-plan edit-task --field inputs` sets the Inputs line."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan_batch, plan_report, plan_review
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"
MADE = "out/data.csv"


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class InputsAfterOutputsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp(prefix="inputs-outputs-")
        self.ws = tracked_mkdtemp(prefix="inputs-ws-")
        _write(os.path.join(self.d, T2 + ".md"), f"# t2\nOutputs: {MADE}\n")

    def reader(self, depends):
        _write(os.path.join(self.d, T1 + ".md"), f"# t1\nInputs: {MADE}\n")
        return [{"id": T1, "wave": 2, "depends": list(depends)}, {"id": T2, "wave": 1, "depends": []}]

    def check(self, ents):
        return plan_report.check_type_inputs(self.d, T1, self.ws, self.ws, ents)

    def test_output_of_depended_task_passes(self):
        self.assertEqual(self.check(self.reader(depends=[T2])), [])

    def test_same_output_without_depends_is_still_rejected(self):
        # decoy: same path, the producer exists in the stage, but the reader does not depend on it
        got = self.check(self.reader(depends=[]))
        self.assertEqual(len(got), 1)
        self.assertIn(MADE, got[0])

    def test_edit_task_inputs_field_sets_the_inputs_line(self):
        txt = "# t1\nPredicted paths: a.py\nInputs: old.csv\n"
        got = cli_plan_batch._apply_fields(self.d, [], None, T1, [("inputs", MADE)], txt)
        self.assertIn(f"Inputs: {MADE}\n", got)
        self.assertNotIn("old.csv", got)

    def test_review_prompt_says_an_output_of_a_depended_task_is_not_missing(self):
        prompt = plan_review.build_prompt(plan_review.KIND_TASK, "f", "/r.md")
        self.assertIn("Outputs of a task the reader lists in Depends", prompt)

    def test_edit_task_inputs_field_adds_a_missing_line(self):
        txt = "# t1\nPredicted paths: a.py\n"
        got = cli_plan_batch._apply_fields(self.d, [], None, T1, [("inputs", MADE)], txt)
        self.assertIn(f"Inputs: {MADE}\n", got)


if __name__ == "__main__":
    unittest.main()
