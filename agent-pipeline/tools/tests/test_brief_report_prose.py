"""Dev and reviewer briefs name a task's report-prose Done criteria and say a missing description is a warning, not a FAIL.

A task without such criteria gets no extra text. The text builders live in plan_report_claims; briefs only calls them.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, plan_report_claims
from pipeline.configuration import WORK_DIR

DEV_PHRASE = "below the VERDICT line"
REVIEW_PHRASE = "never a FAIL on its own"
PROSE_DONE = "Done: C1: the dev report names the files changed. C2: test_x.py passes."
PLAIN_DONE = "Done: C1: test_x.py passes. C2: the diff keeps the public names."


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class BriefReportProseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="brief-report-prose-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)

    def _task_file(self, done):
        d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(d)
        with open(os.path.join(d, "task-1.md"), "w", encoding="utf-8") as f:
            f.write(f"# task-1: a task\n{done}\n")

    def _prompts(self, done):
        self._task_file(done)
        a = _Run("s", self.root)
        task = {"id": "task-1"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=None):
            dev = briefs.prompt_for(a, task, "dev", None, "x1")
            rev = briefs.prompt_for(a, task, "reviewer", None, "x2")
        return dev, rev

    def test_c1_dev_brief_names_report_prose_criteria(self):
        dev, _ = self._prompts(PROSE_DONE)
        self.assertIn("C1", dev)
        self.assertIn("the dev report names the files changed", dev)
        self.assertIn(DEV_PHRASE, dev)

    def test_c2_reviewer_brief_names_report_prose_criteria_as_nit(self):
        _, rev = self._prompts(PROSE_DONE)
        self.assertIn("the dev report names the files changed", rev)
        self.assertIn(REVIEW_PHRASE, rev)

    def test_c3_task_without_report_prose_gets_no_extra_text(self):
        dev, rev = self._prompts(PLAIN_DONE)
        self.assertNotIn(DEV_PHRASE, dev)
        self.assertNotIn(REVIEW_PHRASE, rev)

    def test_c5_builder_text_is_empty_without_criteria(self):
        self.assertEqual(plan_report_claims.dev_report_prose_note(PLAIN_DONE), "")
        self.assertEqual(plan_report_claims.review_report_prose_note(PLAIN_DONE), "")

    def test_c5_builder_names_unlabelled_criterion(self):
        text = "Done: the dev report records the skipped checks."
        self.assertIn("the dev report records the skipped checks", plan_report_claims.dev_report_prose_note(text))
        self.assertIn(REVIEW_PHRASE, plan_report_claims.review_report_prose_note(text))

    def test_c6_prompt_works_in_repo_with_only_the_task_file(self):
        dev, rev = self._prompts(PROSE_DONE)
        self.assertIn(DEV_PHRASE, dev)
        self.assertIn(REVIEW_PHRASE, rev)


if __name__ == "__main__":
    unittest.main()
