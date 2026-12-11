"""Docs belong to the docs step: the dev, fix (rework) and reviewer briefs say so; no brief names the generated INDEX.md."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs

TASK_ID = "t1"
DOCS_PHRASE = "Docs belong to the docs step: never edit a doc"
TASK_TEXT = "Predicted paths: x.py\nGoal: rename foo\nTest: true\n"
DOCS_TASK_TEXT = "Predicted paths: docs/x.md\nGoal: write the x doc\nTest: true\n"


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class BriefDocsRuleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="brief-docs-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)

    def _prompt(self, role, rework_text=None, task_text=TASK_TEXT):
        t = os.path.join(self.root, ".work", "s", TASK_ID + ".md")
        os.makedirs(os.path.dirname(t), exist_ok=True)
        with open(t, "w", encoding="utf-8") as f:
            f.write(task_text)
        rework = None
        if rework_text is not None:
            rework = os.path.join(self.root, "rw.md")
            with open(rework, "w", encoding="utf-8") as f:
                f.write(rework_text)
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            return briefs.prompt_for(_Run("s", self.root), {"id": TASK_ID}, role, rework, "x1")

    def test_dev_brief_says_docs_belong_to_docs_step(self):
        self.assertIn(DOCS_PHRASE, self._prompt("dev"))

    def test_fix_brief_says_docs_belong_to_docs_step(self):
        prompt = self._prompt("dev", rework_text="- finding: rename foo missed in bar.py\n")
        self.assertIn(DOCS_PHRASE, prompt)

    def test_reviewer_brief_says_docs_belong_to_docs_step(self):
        self.assertIn(DOCS_PHRASE, self._prompt("reviewer"))

    def test_mixed_task_naming_a_doc_may_write_that_doc(self):
        mixed = "Predicted paths: x.py, docs/x.md\nGoal: rename foo and write the x doc\nTest: true\n"
        prompt = self._prompt("dev", task_text=mixed)
        self.assertIn(DOCS_PHRASE, prompt)
        self.assertIn("unless the task's Predicted paths name that doc", prompt)
        self.assertNotIn("do not edit them", prompt)

    def test_docs_task_dev_brief_does_not_forbid_docs(self):
        self.assertNotIn(DOCS_PHRASE, self._prompt("dev", task_text=DOCS_TASK_TEXT))

    def test_docs_task_reviewer_brief_does_not_forbid_docs(self):
        self.assertNotIn(DOCS_PHRASE, self._prompt("reviewer", task_text=DOCS_TASK_TEXT))

    def test_no_brief_names_index_file(self):
        for role, rework in (("dev", None), ("dev", "- finding: x\n"), ("reviewer", None)):
            self.assertNotIn("INDEX.md", self._prompt(role, rework))
