"""The dev and reviewer agent files carry the exact lp code-nav commands and a pointer to the code-nav practices file, their briefs do not repeat them; the briefs render in a repo without claude-safe files."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs

TASK_ID = "t1"
AGENTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents")
NAV_ROLES = ["dev", "reviewer"]
NAV_PHRASES = [
    "lp nav def|refs|hover",
    "lp find",
    "practices/code-nav.md",
]


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class BriefCodeNavTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="brief-code-nav-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)
        task_file = os.path.join(self.root, ".work", "s", TASK_ID + ".md")
        os.makedirs(os.path.dirname(task_file), exist_ok=True)
        with open(task_file, "w", encoding="utf-8") as f:
            f.write("Predicted paths: x.py\nGoal: rename foo\nTest: true\n")
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        job = mock.patch("pipeline.briefs.job_info", return_value=info)
        job.start()
        self.addCleanup(job.stop)

    def _prompt(self, role):
        return briefs.prompt_for(_Run("s", self.root), {"id": TASK_ID}, role, None, "x1")

    def test_code_nav_is_in_the_agent_file_and_not_again_in_the_brief(self):
        for role in NAV_ROLES:
            with self.subTest(role=role):
                with open(os.path.join(AGENTS_DIR, role + ".md"), encoding="utf-8") as f:
                    text = f.read()
                self.assertEqual([p for p in NAV_PHRASES if p not in text], [])
                self.assertNotIn("lp nav", self._prompt(role))

    def test_brief_renders_in_a_repo_without_claude_safe_files(self):
        # the temp root holds only the task file: no agent-pipeline tree, no practices files
        for role in NAV_ROLES:
            with self.subTest(role=role):
                self.assertIn(TASK_ID + ".md", self._prompt(role))
