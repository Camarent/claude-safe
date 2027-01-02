"""The warning before the turn cap of a vibe session: a fake vibe reads the hooks.toml of its home and runs the hooks as Vibe does, turn by turn."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude
from pipeline import provider_vibe as pv
from pipeline.configuration import ENV_SCRATCH_DIR, MISTRAL_LARGE, PROVIDER_ROUTES, VIBE_TURN_WARN_TEXT
from pipeline.turn_caps import warn_turn
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

CAP = 8
# one turn: the pre_llm hooks, then a tool call with its post_tool hooks, in the main session and in a subagent. Logs the text each call adds for the model.
FAKE_VIBE = """
import json, os, subprocess, sys, tomllib
args = sys.argv[1:]
with open(os.path.join(os.environ["VIBE_HOME"], "hooks.toml"), "rb") as f:
    hooks = tomllib.load(f)["hooks"]

def fire(kind, **payload):
    runs = [subprocess.run(h["command"], shell=True, input=json.dumps(payload), capture_output=True, text=True) for h in hooks if h["type"] == kind]
    return "".join(r.stdout + r.stderr for r in runs if r.returncode or r.stdout)

seen = []
for turn in range(1, int(args[args.index("--max-turns") + 1]) + 1):
    for ids in ({{"session_id": "main", "parent_session_id": None}}, {{"session_id": "sub", "parent_session_id": "main"}}):
        fire("pre_llm", **ids)
        out = fire("post_tool", tool_name="read_file", **ids)
        if out:
            seen.append([turn, ids["session_id"], json.loads(out)["hook_specific_output"]["additional_context"]])
with open({log!r}, "w", encoding="utf-8") as f:
    json.dump(seen, f)
with open(os.path.join(args[args.index("--output-dir") + 1], "export.json"), "w", encoding="utf-8") as f:
    json.dump({{"usage": {{}}, "steps": 1, "result": "ok"}}, f)
"""


class VibeTurnWarningTest(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.tmp = Path(tracked_mkdtemp(prefix="vibe-turns-")).resolve()
        (self.tmp / "wt").mkdir()
        env = mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: str(self.tmp / "scratch")})
        env.start()
        self.addCleanup(env.stop)

    def _seen(self, prompt="go"):
        log, fake = self.tmp / "seen.json", self.tmp / "vibe.py"
        fake.write_text(FAKE_VIBE.format(log=str(log)), encoding="utf-8")
        route = {"model": MISTRAL_LARGE, "reasoning": "medium", "max_turns": CAP, "time_limit": 60}
        out = pv.run(route, prompt, str(self.tmp / "wt"), 60, {}, ("Read",), shape=claude.usage, vibe_cmd=(sys.executable, "-I", str(fake)))
        self.assertFalse(out["clean_failure"], out)
        return json.loads(log.read_text(encoding="utf-8"))

    def test_from_three_quarters_of_the_cap_each_call_tells_the_session_to_write_its_report(self):
        seen = self._seen()
        self.assertEqual([(turn, who) for turn, who, _ in seen], [(6, "main"), (7, "main"), (8, "main")])
        self.assertIn(f"Turn 6 of {CAP}", seen[0][2])
        self.assertIn("write your report now", seen[0][2])
        self.assertIn(VIBE_TURN_WARN_TEXT, seen[0][2])

    def test_the_budget_of_the_brief_is_the_cap_the_warning_names(self):
        seen = self._seen("go\nturns <= 4\n")
        self.assertEqual(seen[0][0], warn_turn(4))
        self.assertIn("of 4", seen[0][2])

    def test_a_hook_without_input_lets_the_call_pass(self):
        from pipeline.vibe_confine import hook_main

        with mock.patch("sys.stdin") as stdin, mock.patch("builtins.print") as said:
            stdin.read.return_value = "no json"
            self.assertEqual(hook_main(["post-tool", "/w", "/s", str(self.tmp), "1", "2"]), 0)
        said.assert_not_called()

    def test_every_route_has_time_for_its_turns(self):
        """A turn takes 6 to 7 s: the turn cap, with its warning, has to come before the time limit, which has none."""
        for role, _tier, _provider, _model, _effort, turns, seconds in PROVIDER_ROUTES:
            self.assertLessEqual(turns * 7, seconds, role)


if __name__ == "__main__":
    unittest.main()
