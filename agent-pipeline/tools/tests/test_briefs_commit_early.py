"""The dev brief tells a dev to commit each passing part early; the retry brief keeps the lead's commit; the reviewer agent file allows gate-forced doc edits."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.whole_brief import whole_brief

KEEP_LEAD_COMMIT = "Do not rewrite or revert a commit the lead made: build on it."
DOC_FORCED = "nor a docs file a gate forces (a test requires the row, a link check fails on a deleted module, or a generated file must match)"
REVIEWER = os.path.join(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents"), "reviewer.md")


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
        info = mock.patch("pipeline.briefs.job_info", return_value={"branch": "job/s-tk1", "repos": {"repo": self.ws}, "base": "dev"})
        info.start()
        self.addCleanup(info.stop)

    def _prompt(self, role, rework_file=None):
        return whole_brief(self.a, {"id": "tk1"}, role, rework_file, "x1")

    def test_dev_prompt_tells_dev_to_commit_early_with_wt_commit(self):
        prompt = self._prompt("dev")
        self.assertIn("Commit early: when a part of the task passes its Test line, commit it at once, so a session cut by time keeps its work", prompt)
        self.assertIn("wt.py commit --stage s --task tk1", prompt)
        self.assertIn(f"--dir {self.ws}", prompt)

    def test_the_brief_of_a_worktree_dev_shows_one_form_of_its_work_paths(self):
        """A relative `.work/...` does not exist in the job worktree, and a model built a path below `.wt` from the two forms."""
        prompt = self._prompt("dev")
        work = f"{self.ws}/.work/s"
        self.assertIn(f"It belongs in `{work}/reports`, not below `.wt`", prompt)
        self.assertIn(f"write the file {work}/reports/report-x1.md.in with your file tool", prompt)
        self.assertIn(f"Scratchpad for temp files and logs: {work}/tmp/", prompt)
        self.assertEqual(prompt.count(".work/s/"), prompt.count(f"{work}/"))

    def test_in_place_dev_prompt_tells_dev_to_commit_early(self):
        with mock.patch("pipeline.briefs.job_info", return_value=None):
            prompt = self._prompt("dev")
        self.assertIn("Work in place on", prompt)
        self.assertIn("commit.py --subject", prompt)
        self.assertNotIn("wt.py commit", prompt)
        self.assertIn("Commit early: when a part of the task passes its Test line, commit it at once, so a session cut by time keeps its work", prompt)

    def test_retry_dev_prompt_keeps_lead_commit(self):
        prompt = self._prompt("dev", "rw.md")
        self.assertIn(KEEP_LEAD_COMMIT, prompt)

    def test_reviewer_file_allows_gate_forced_doc_edit(self):
        with open(REVIEWER, encoding="utf-8") as f:
            self.assertIn(DOC_FORCED, f.read())


if __name__ == "__main__":
    unittest.main()
