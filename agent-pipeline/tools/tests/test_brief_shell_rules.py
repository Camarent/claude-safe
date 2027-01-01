"""The dev, reviewer and architect briefs carry the Bash rules (one command per call, no chains, git -C never cd); the architect agent file greps each name a task uses."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.whole_brief import whole_brief

TASK_ID = "t1"
BASH_PHRASES = [
    "One Bash command per call",
    "`git -C <dir>` never `cd <dir>`",
    "No `;`, `&&`, `|` chains outside the qrun form",
]
ARCHITECT_GREP_RULE = "Grep every symbol, file and test filter a task names"
ROLES_WITH_BASH_RULES = ["dev", "reviewer", "architect"]
# These files point to practices/bash.md for the Bash rules (the brief states them); scout has no driver brief, so its file states them.
BASH_POINTER_FILES = ["architect.md", "dev.md", "reviewer.md"]
AGENT_FILES = ["scout.md"]
AGENTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "agents")


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class BriefShellRulesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="brief-shell-rules-")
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
        return whole_brief(_Run("s", self.root), {"id": TASK_ID}, role, None, "x1")

    def test_each_role_brief_and_agent_file_states_every_bash_rule(self):
        for role in ROLES_WITH_BASH_RULES:
            with self.subTest(role=role):
                prompt = self._prompt(role)
                for phrase in BASH_PHRASES:
                    self.assertIn(phrase, prompt)
        for name in AGENT_FILES:
            with self.subTest(agent=name):
                with open(os.path.join(AGENTS_DIR, name), encoding="utf-8") as f:
                    text = f.read()
                self.assertEqual([p for p in BASH_PHRASES if p not in text], [])
        for name in BASH_POINTER_FILES:
            with self.subTest(agent=name), open(os.path.join(AGENTS_DIR, name), encoding="utf-8") as f:
                self.assertIn("practices/bash.md", f.read())

    def test_architect_agent_file_greps_every_name_a_task_uses(self):
        with open(os.path.join(AGENTS_DIR, "architect.md"), encoding="utf-8") as f:
            self.assertIn(ARCHITECT_GREP_RULE, f.read())
