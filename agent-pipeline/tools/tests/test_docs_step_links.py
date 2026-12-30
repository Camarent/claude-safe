"""final-docs brief: the writer runs the links command (pipeline.json `docs_links_cmd`) and fixes links a refactor broke; pr-ready runs the same command as a gate."""

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import phases

REPO = os.path.dirname(os.path.dirname(TOOLS))
LINKS_CMD = "scripts/dev.sh links"
LINKS_NOTE = f"Run `{LINKS_CMD}` and fix the links a refactor broke; refactor tasks and devs never edit docs."


class DocsStepLinks(unittest.TestCase):
    def _step_text(self, root):
        return phases._docs_step(SimpleNamespace(stage="s1", dir=root), {})["prompt"]

    def test_brief_names_the_links_command_and_rule(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump({"docs_links_cmd": LINKS_CMD}, f)
            text = self._step_text(root)
        self.assertIn(LINKS_NOTE, text)

    def test_brief_follows_the_pipeline_json_setting(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump({"docs_links_cmd": "make links"}, f)
            text = self._step_text(root)
        self.assertIn("Run `make links` and fix the links a refactor broke", text)
        self.assertNotIn(LINKS_CMD, text)

    def test_no_setting_names_no_command(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertNotIn("fix the links a refactor broke", self._step_text(root))

    def test_empty_setting_drops_the_links_sentence(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump({"docs_links_cmd": ""}, f)
            text = self._step_text(root)
        self.assertNotIn("fix the links a refactor broke", text)
        self.assertIn("write nothing. Changed files:", text)

    def test_pr_ready_gates_run_the_links_command(self):
        # pr-ready runs every gate list (all_gates_of); the links gate sits in gates_final
        with open(os.path.join(REPO, "pipeline.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        cmds = [g["cmd"] for key in ("gates", "gates_merge", "gates_final") for g in cfg.get(key, [])]
        self.assertIn(LINKS_CMD, cmds)


if __name__ == "__main__":
    unittest.main()
