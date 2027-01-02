"""The settings.json template installed into every home carries no owner identity, and its hooks keep the pinned guard wiring."""

import glob
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.abspath(os.path.join(HERE, "..", "..", "settings.json"))  # agent-pipeline/settings.json
IDENTITY = re.compile(
    r"\b[Oo]wner\b|@[a-z0-9.-]+\.[a-z]{2,}|" + "/" + r"home/"
)  # split: this file is tracked, so the home-path scan would find the prefix written whole
GUARD_NAME = re.compile(r"cs-([a-z-]+)-guard")
# Pinned wiring: 6 hook commands (snip hook, 4 guards, 1 SessionStart re-inject) and the 4 cs-*-guard names they call.
HOOK_COMMAND_COUNT = 6
GUARD_NAMES = {"cmd", "review", "write", "model"}


def load():
    with open(SETTINGS, encoding="utf-8") as f:
        return json.load(f)


def strings(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)
    elif isinstance(node, str):
        yield node


def hook_commands(data):
    return [hook["command"] for entries in data.get("hooks", {}).values() for entry in entries for hook in entry.get("hooks", []) if "command" in hook]


class SettingsTemplateTest(unittest.TestCase):
    def setUp(self):
        self.data = load()

    def test_parses_as_json_object(self):
        self.assertIsInstance(self.data, dict)

    def test_no_owner_identity_in_any_string(self):
        bad = [s[:120] for s in strings(self.data) if IDENTITY.search(s)]
        self.assertEqual(bad, [])

    def test_hook_wiring_is_pinned(self):
        commands = hook_commands(self.data)
        self.assertEqual(len(commands), HOOK_COMMAND_COUNT)
        found = {m for c in commands for m in GUARD_NAME.findall(c)}
        self.assertEqual(found, GUARD_NAMES)

    def test_a_guard_that_fails_blocks_the_call(self):
        """A hook that times out or ends with an unknown exit code lets the call through unless its handler says `onFailure: block`."""
        handlers = [hook for entries in self.data["hooks"].values() for entry in entries for hook in entry["hooks"]]
        blocking = {m for hook in handlers if hook.get("onFailure") == "block" for m in GUARD_NAME.findall(hook["command"])}
        self.assertEqual(blocking, GUARD_NAMES)
        self.assertEqual([hook["command"] for hook in handlers if "onFailure" in hook and not GUARD_NAME.search(hook["command"])], [])

    def test_template_exists(self):
        self.assertTrue(glob.glob(SETTINGS))


if __name__ == "__main__":
    unittest.main()
