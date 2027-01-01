"""final-docs brief: the writer runs the links command (pipeline.json `docs_links_cmd`) and fixes links a refactor broke; pr-ready runs the same command as a step of its check gate."""

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import phases
from tests.support.ci_drift import check_steps, repo_cfg

REPO = os.path.dirname(os.path.dirname(TOOLS))
LINKS_CMD = "scripts/dev.sh links"
LINKS_NOTE = f"Run `{LINKS_CMD}` and fix the links a refactor broke; refactor tasks and devs never edit docs."


class DocsStepLinks(unittest.TestCase):
    def _step_text(self, root):
        return phases._docs_step(SimpleNamespace(stage="s1", dir=root), {})["prompt"]

    def test_brief_has_no_links_sentence_when_the_project_names_no_command(self):
        with tempfile.TemporaryDirectory() as root:
            text = self._step_text(root)
        self.assertNotIn("fix the links a refactor broke", text)

    def test_this_repo_names_its_links_command_and_rule(self):
        self.assertIn(LINKS_NOTE, self._step_text(REPO))

    def test_brief_follows_the_pipeline_json_setting(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump({"docs_links_cmd": "make links"}, f)
            text = self._step_text(root)
        self.assertIn("Run `make links` and fix the links a refactor broke", text)
        self.assertNotIn(LINKS_CMD, text)

    def test_empty_setting_drops_the_links_sentence(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump({"docs_links_cmd": ""}, f)
            text = self._step_text(root)
        self.assertNotIn("fix the links a refactor broke", text)
        self.assertIn("write nothing. Changed files:", text)

    def test_pr_ready_gates_run_the_links_command(self):
        # pr-ready runs every gate list; the links command is a step of the check gate
        self.assertIn("scripts/dev.sh check", [g["cmd"] for g in repo_cfg()["gates"]])
        with open(os.path.join(REPO, "scripts", "dev.sh"), encoding="utf-8") as f:
            self.assertIn(LINKS_CMD.split()[-1], check_steps(f.read()))


if __name__ == "__main__":
    unittest.main()
