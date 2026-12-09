"""The dev brief tells a dev to commit each passing part early; the retry brief keeps the lead's commit; the reviewer brief allows gate-forced doc edits."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs

KEEP_LEAD_COMMIT = "Do not rewrite or revert a commit the lead made: build on it."
DOC_FORCED = "A doc edit forced by a named gate (a link-check test on a deleted module) is in scope"


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class CommitEarlyBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="commit-early-brief-")
        self.addCleanup(tmp.cleanup)
        self.ws = os.path.abspath(tmp.name)
        self.a = _Run("s", self.ws)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        info = mock.patch("pipeline.briefs.job_info", return_value=None)
        info.start()
        self.addCleanup(info.stop)

    def _prompt(self, role, rework_file=None):
        return briefs.prompt_for(self.a, {"id": "tk1"}, role, rework_file, "x1")

    def test_dev_prompt_tells_dev_to_commit_early_with_wt_commit(self):
        prompt = self._prompt("dev")
        self.assertIn("Commit early: when a part of the task passes its Test line, commit it at once with", prompt)
        self.assertIn("wt.py commit --stage s --task tk1", prompt)
        self.assertIn(f"--dir {self.ws}", prompt)

    def test_retry_dev_prompt_keeps_lead_commit(self):
        prompt = self._prompt("dev", "rw.md")
        self.assertIn(KEEP_LEAD_COMMIT, prompt)

    def test_reviewer_prompt_allows_gate_forced_doc_edit(self):
        prompt = self._prompt("reviewer")
        self.assertIn(DOC_FORCED, prompt)
        self.assertIn("do not fail it for a file missing from the predicted paths", prompt)


if __name__ == "__main__":
    unittest.main()
