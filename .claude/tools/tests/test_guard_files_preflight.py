"""settings.json guard hooks: each guard hook command prints one readable stderr line when its guard is missing."""

import json
import os
import sys
import unittest

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline.configuration import GUARD_COMMANDS, GUARD_INSTALL_FIX

SETTINGS_PATH = os.path.join(os.path.dirname(TOOLS_DIR), "settings.json")
MISSING_MSG = "not on PATH"


def hook_commands(node):
    """Every hook `command` string in a settings tree, depth first."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "command" and isinstance(value, str):
                yield value
            else:
                yield from hook_commands(value)
    elif isinstance(node, list):
        for item in node:
            yield from hook_commands(item)


class GuardHookMessageTest(unittest.TestCase):
    def setUp(self):
        with open(SETTINGS_PATH, encoding="utf-8") as fh:
            self.commands = list(hook_commands(json.load(fh)))

    def guard_hook(self, name):
        found = [c for c in self.commands if c.startswith(f"command -v {name} ")]
        self.assertEqual(len(found), 1, f"expected one hook for {name}")
        return found[0]

    def test_each_guard_hook_prints_missing_message_to_stderr(self):
        for name in GUARD_COMMANDS:
            with self.subTest(guard=name):
                command = self.guard_hook(name)
                self.assertIn(MISSING_MSG, command)
                self.assertIn(f'echo "{name} {MISSING_MSG}', command)
                self.assertIn(GUARD_INSTALL_FIX, command)
                self.assertIn(">&2", command)

    def test_cmd_review_model_guards_exit_2_write_guard_exits_0(self):
        for name in GUARD_COMMANDS:
            with self.subTest(guard=name):
                command = self.guard_hook(name)
                expected = "exit 0" if name == "cs-write-guard" else "exit 2"
                self.assertIn(expected, command)


if __name__ == "__main__":
    unittest.main()
