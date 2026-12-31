"""Docs belong to the docs step: the dev and reviewer agent files say so, with the exceptions; no brief names the generated INDEX.md."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs

TASK_ID = "t1"
AGENTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents")
DOCS_PHRASES = {
    "dev.md": ["devs never write docs prose; the final-docs step does", "a doc your Predicted paths name, and a docs file a gate forces"],
    "reviewer.md": [
        "reviewers never write docs prose; the final-docs step does",
        "never FAIL a doc edit the task's Predicted paths name, nor a docs file a gate forces",
    ],
}
TASK_TEXT = "Predicted paths: x.py\nGoal: rename foo\nTest: true\n"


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

    def test_agent_files_say_docs_belong_to_the_docs_step(self):
        for name, phrases in DOCS_PHRASES.items():
            with self.subTest(agent=name), open(os.path.join(AGENTS_DIR, name), encoding="utf-8") as f:
                text = f.read()
                self.assertEqual([p for p in phrases if p not in text], [])

    def test_no_brief_names_index_file(self):
        for role, rework in (("dev", None), ("dev", "- finding: x\n"), ("reviewer", None)):
            self.assertNotIn("INDEX.md", self._prompt(role, rework))
