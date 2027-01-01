"""The dev brief names the project's check commands, which the driver runs (project_commands.driver_commands), forbids running them in the dev's own Bash call, and says a timed-out call is DONE, not BLOCKED."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.whole_brief import whole_brief

TASK_ID = "t1"
FULL_CMDS = ["make full-check", "scripts/dev.sh cov"]
FORMAT_CMD = "scripts/dev.sh fmt"
NEVER_PHRASE = "never in your own Bash call"


def checks(*cmds):
    """-> the settings of a project whose driver runs CMDS."""
    return {"worktrees": True, "gates": [{"name": f"g{i}", "cmd": c} for i, c in enumerate(cmds)]}


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class DevGateBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dev-gate-brief-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)

    def _write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def _dev_prompt(self, cfg):
        self._write("pipeline.local.json", json.dumps(cfg))
        self._write(os.path.join(".work", "s", TASK_ID + ".md"), "Predicted paths: x.py\nGoal: rename foo\nTest: true\n")
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            return whole_brief(_Run("s", self.root), {"id": TASK_ID}, "dev", None, "x1")

    def test_dev_brief_names_every_full_gate_command_of_the_config(self):
        prompt = self._dev_prompt(checks(*FULL_CMDS))
        self.assertIn(NEVER_PHRASE, prompt)
        for cmd in FULL_CMDS:
            self.assertIn("`" + cmd + "`", prompt)

    def test_dev_brief_takes_the_commands_from_the_setting_not_a_literal(self):
        prompt = self._dev_prompt(checks("only-this-gate"))
        self.assertIn("`only-this-gate`", prompt)
        self.assertNotIn("scripts/dev.sh cov", prompt)

    def test_dev_brief_has_no_full_gate_line_when_none_is_configured(self):
        cfgs: list[dict] = [{}, checks()]
        for cfg in cfgs:
            with self.subTest(cfg):
                self.assertNotIn(NEVER_PHRASE, self._dev_prompt(cfg))  # the permanent rule is in agents/dev.md

    def test_dev_brief_names_the_format_command_for_the_changed_files(self):
        prompt = self._dev_prompt({**checks(*FULL_CMDS), "dev_format_cmd": FORMAT_CMD})
        self.assertIn(f"Format the files you changed with `{FORMAT_CMD}` before you report.", prompt)

    def test_dev_brief_has_no_format_line_when_no_format_command_is_set(self):
        prompt = self._dev_prompt(checks(*FULL_CMDS))
        self.assertNotIn("Format the files you changed", prompt)

    def test_reviewer_prompt_has_no_full_gate_rule(self):
        self._write("pipeline.local.json", json.dumps(checks(*FULL_CMDS)))
        self._write(os.path.join(".work", "s", TASK_ID + ".md"), "Predicted paths: x.py\nGoal: rename foo\nTest: true\n")
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            rev = whole_brief(_Run("s", self.root), {"id": TASK_ID}, "reviewer", None, "x2")
        self.assertNotIn(NEVER_PHRASE, rev)


if __name__ == "__main__":
    unittest.main()
