"""The dev brief asks for the `mutation: <what was changed>` report line only when the Done line asks a mutation or a predicted path is a test file."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs

TASK_ID = "t1"
MUTATION_PHRASE = "Name the mutation in the report as `mutation: <what was changed, or none>` before reporting"


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class MutationRuleBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="brief-mutation-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)

    def _dev_prompt(self, task_text):
        t = os.path.join(self.root, ".work", "s", TASK_ID + ".md")
        os.makedirs(os.path.dirname(t), exist_ok=True)
        with open(t, "w", encoding="utf-8") as f:
            f.write(task_text)
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            return briefs.prompt_for(_Run("s", self.root), {"id": TASK_ID}, "dev", None, "x1")

    def test_done_asking_a_mutation_brief_has_mutation_line(self):
        prompt = self._dev_prompt("Predicted paths: x.py\nGoal: tidy\nDone: C4: mutation: drop the rule; the test goes red\nTest: true\n")
        self.assertIn(MUTATION_PHRASE, prompt)

    def test_predicted_test_file_brief_has_mutation_line(self):
        prompt = self._dev_prompt("Predicted paths: x.py, agent-pipeline/tools/tests/test_x.py\nGoal: tidy\nDone: C1: x works\nTest: true\n")
        self.assertIn(MUTATION_PHRASE, prompt)

    def test_task_with_neither_trigger_has_no_mutation_line(self):
        prompt = self._dev_prompt("Predicted paths: x.py\nGoal: rename foo\nDone: C1: foo is bar\nTest: true\n")
        self.assertNotIn(MUTATION_PHRASE, prompt)


if __name__ == "__main__":
    unittest.main()
