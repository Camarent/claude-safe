"""Characterization of the cmd_guard.py split: every name cmd_guard.py defined before the split stays importable from cmd_guard (the hook
entry keeps its CLI and shim), the moved group (ASSIGN_WORDS, parse, and the sed and servectl rules from _quiet_flag through servectl_why)
lives in cmd_guard_rules.py, and both modules stay under 500 lines."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import cmd_guard
import cmd_guard_rules

LINE_LIMIT = 500

# names cmd_guard.py defined (defs, classes, assigns, try-block imports) before the split, pinned as they were
HEAD_DEFINED = [
    "IMPORT_FAILURE",
    "is_qrun",
    "pipe_tail_ok",
    "read_only_tail",
    "strip_prefix",
    "split_commands",
    "strip_heredocs",
    "ENV_PROJECT_DIR",
    "load_runners",
    "compile_runners",
    "TEST_HEAD",
    "BAD_RUNNERS",
    "ASSIGN_WORDS",
    "SHELL_C",
    "shell_c_bodies",
    "strip_quotes",
    "unquoted_segments",
    "parse",
    "SERVE_HEAD",
    "SERVE_BIND",
    "serve_why",
    "OPERATORS",
    "QRUN_MSG",
    "_chain_ok",
    "qrun_why",
    "git_words",
    "in_cwd",
    "git_suggestion",
    "cd_git_why",
    "UNSAFE_DIR",
    "ANY_ARGS_OK",
    "STDIN_FILTERS",
    "BENIGN_REDIRECT",
    "REDIRECT_SUBST",
    "cwd_dependent",
    "plain_cd",
    "insert_git_c",
    "git_seg_with_dir",
    "after_cd_segment",
    "_cd_target",
    "_segment_rows",
    "_CdScope",
    "rewrite_cd_git",
    "_append_seg",
    "_group_body",
    "_quiet_flag",
    "_sed_scripts",
    "sed_why",
    "_sed_bad",
    "servectl_why",
    "segments_why",
    "verdict_rule",
    "verdict",
    "check",
    "main",
]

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


def _lines(name):
    with open(os.path.join(TOOLS, name), encoding="utf-8") as fh:
        return fh.read().count("\n")


class SplitCmdGuard(unittest.TestCase):
    def test_every_head_name_importable_from_entry(self):
        missing = [n for n in HEAD_DEFINED if not hasattr(cmd_guard, n)]
        self.assertEqual(missing, [])

    def test_moved_group_lives_in_rules_module(self):
        for name in MOVED:
            self.assertIs(getattr(cmd_guard, name), getattr(cmd_guard_rules, name), name)
        self.assertEqual(cmd_guard.sed_why.__module__, "cmd_guard_rules")
        self.assertEqual(cmd_guard.servectl_why.__module__, "cmd_guard_rules")

    def test_moved_group_keeps_behaviour(self):
        self.assertTrue(cmd_guard.parse("export X=1 pytest")[2])
        self.assertEqual(cmd_guard.parse("X=1 pytest")[1], "pytest")

    def test_both_modules_under_limit(self):
        self.assertLess(_lines("cmd_guard.py"), LINE_LIMIT)
        self.assertLess(_lines("cmd_guard_rules.py"), LINE_LIMIT)


if __name__ == "__main__":
    unittest.main()
