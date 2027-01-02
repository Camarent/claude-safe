"""The thinking level of a vibe run: the route names the pipeline's level, the model gets one it accepts. The vibe command is a fake."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import claude, vibe_thinking
from pipeline import provider_vibe as pv
from pipeline.configuration import ENV_SCRATCH_DIR, MISTRAL_FLASH, MISTRAL_LARGE, PROVIDER_PRICES, PROVIDER_ROUTES, VIBE_MODEL_THINKING
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

FAKE_VIBE = """
import json, os, sys
args = sys.argv[1:]
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\\n")
export = {{"usage": {{}}, "steps": 1, "result": "VERDICT: DONE\\ndone", "tool_calls": []}}
with open(os.path.join(args[args.index("--output-dir") + 1], "export.json"), "w", encoding="utf-8") as f:
    json.dump(export, f)
"""


class VibeThinkingTests(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        tmp = tracked_mkdtemp(prefix="pv-think-")
        self.cwd = os.path.join(tmp, "worktree")
        os.makedirs(self.cwd)
        self.log = os.path.join(tmp, "calls.jsonl")
        fake = os.path.join(tmp, "fake_vibe.py")
        Path(fake).write_text(FAKE_VIBE.format(log=self.log), encoding="utf-8")
        self.vibe = (sys.executable, "-I", fake)
        env = mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: os.path.join(tmp, "scratch")}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def sent(self, model, requested="medium"):
        """-> (the --thinking value of the vibe call, None without the flag; the text the run printed to stderr)."""
        route = {"model": model, "reasoning": requested, "max_turns": 5, "time_limit": 9}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            pv.run(route, "task", self.cwd, 30, {}, ("Read",), shape=claude.usage, vibe_cmd=self.vibe)
        with open(self.log, encoding="utf-8") as f:
            argv = json.loads(f.read().splitlines()[-1])
        level = argv[argv.index("--thinking") + 1] if "--thinking" in argv else None
        return level, err.getvalue()

    def test_a_refused_level_becomes_the_nearest_accepted_level_above(self):
        level, log = self.sent(MISTRAL_FLASH)
        self.assertEqual(level, "high")
        self.assertIn("requested medium, sent high", log)

    def test_an_accepted_level_is_sent_as_requested(self):
        level, log = self.sent(MISTRAL_LARGE)
        self.assertEqual(level, "medium")
        self.assertIn("requested medium, sent medium", log)

    def test_an_unknown_model_gets_the_level_unchanged(self):
        self.assertEqual(self.sent("some-model")[0], "medium")

    def test_a_model_with_an_empty_table_gets_no_level_flag(self):
        with mock.patch.object(vibe_thinking, "VIBE_MODEL_THINKING", (("plain", ()),)):
            level, log = self.sent("plain")
        self.assertIsNone(level)
        self.assertIn("requested medium, sent none", log)

    def test_with_nothing_accepted_above_the_nearest_below_is_sent(self):
        with mock.patch.object(vibe_thinking, "VIBE_MODEL_THINKING", (("low-only", ("low",)),)):
            self.assertEqual(self.sent("low-only", "high")[0], "low")

    def test_each_priced_model_gets_a_level_it_accepts_for_medium(self):
        expected = {MISTRAL_LARGE: "medium", MISTRAL_FLASH: "high", "mistral-5-nano": "high"}
        self.assertEqual({row[0]: vibe_thinking.sent_thinking(row[0], "medium") for row in PROVIDER_PRICES}, expected)
        self.assertEqual(dict(VIBE_MODEL_THINKING)["zai-glm-5-3-flash"], ("low", "high", "max"))

    def test_the_mistral_dev_rung_runs_on_flash(self):
        dev = next(row for row in PROVIDER_ROUTES if row[:2] == ("dev", 2))
        self.assertEqual(dev[3:5], (MISTRAL_FLASH, "medium"))


if __name__ == "__main__":
    unittest.main()
