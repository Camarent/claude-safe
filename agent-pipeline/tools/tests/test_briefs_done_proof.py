"""The review brief and the rework brief after a red review name the task file as the place for a Done item whose proof is not in the diff."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs
from pipeline.configuration import DONE_PROOF_NOTE
from pipeline.configuration.verdicts import DEV, REVIEWER

TASK_ID = "t1"
AGENTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")
TASK_TEXT = "Predicted paths: x.py\nGoal: tidy\nDone: C1: x\nTest: true\n"


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class DoneProofBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="done-proof-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)
        self.task_file = os.path.join(self.root, ".work", "s", TASK_ID + ".md")

    def _prompt(self, role, rework_text=None):
        os.makedirs(os.path.dirname(self.task_file), exist_ok=True)
        with open(self.task_file, "w", encoding="utf-8") as f:
            f.write(TASK_TEXT)
        rework = None
        if rework_text is not None:
            rework = os.path.join(self.root, "rw.md")
            with open(rework, "w", encoding="utf-8") as f:
                f.write(rework_text)
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            return briefs.prompt_for(_Run("s", self.root), {"id": TASK_ID}, role, rework, "x1")

    def test_review_brief_names_task_file_for_done_proof(self):
        prompt = self._prompt(REVIEWER)
        self.assertIn(DONE_PROOF_NOTE.format(path=self.task_file), prompt)
        self.assertIn("keep `VERDICT: FAIL` on line 1 and add the line `PLAN-ERROR: <what to fix>`", prompt)
        self.assertIn("A Done item on the report's own text is judged by the report, and a mutation item by running the mutation.", prompt)

    def test_rework_brief_leaves_the_done_proof_rule_to_the_agent_file(self):
        prompt = self._prompt(DEV, rework_text="- fix the lint\n")
        self.assertNotIn(DONE_PROOF_NOTE.format(path=self.task_file), prompt)
        with open(os.path.join(AGENTS_DIR, "dev.md"), encoding="utf-8") as f:
            self.assertIn("a Done item that no diff can prove, except one on the report's own text or a mutation: your report proves those", f.read())

    def test_first_dev_brief_has_no_done_proof_note(self):
        prompt = self._prompt(DEV)
        self.assertNotIn(DONE_PROOF_NOTE.format(path=self.task_file), prompt)


if __name__ == "__main__":
    unittest.main()
