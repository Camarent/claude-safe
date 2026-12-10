"""Characterization of the cmd_guard.py split: the moved group (ASSIGN_WORDS, parse, and the sed and servectl rules from _quiet_flag through
servectl_why) lives in cmd_guard_rules.py and keeps its behaviour. The importable and line-limit checks live in test_split_modules.py."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import cmd_guard
import cmd_guard_rules

# the group moved to cmd_guard_rules.py: ASSIGN_WORDS and parse (the helper the sed and servectl rules call), then the
# sed and servectl rules from _quiet_flag through servectl_why
MOVED = [
    "ASSIGN_WORDS",
    "parse",
    "_quiet_flag",
    "_sed_scripts",
    "sed_why",
    "_sed_bad",
    "servectl_why",
]


class SplitCmdGuard(unittest.TestCase):
    def test_moved_group_lives_in_rules_module(self):
        for name in MOVED:
            self.assertIs(getattr(cmd_guard, name), getattr(cmd_guard_rules, name), name)
        self.assertEqual(cmd_guard.sed_why.__module__, "cmd_guard_rules")
        self.assertEqual(cmd_guard.servectl_why.__module__, "cmd_guard_rules")

    def test_moved_group_keeps_behaviour(self):
        self.assertTrue(cmd_guard.parse("export X=1 pytest")[2])
        self.assertEqual(cmd_guard.parse("X=1 pytest")[1], "pytest")


if __name__ == "__main__":
    unittest.main()
