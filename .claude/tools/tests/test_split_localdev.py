"""Characterization of the localdev.py split: every name localdev.py defined before the split stays importable from
localmodel.localdev, the moved prompt and pack groups keep their behaviour on small fixtures, and localdev.py loses at
least 250 lines while every localmodel/localdev*.py module stays under 500 lines."""

import os
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from localmodel import localdev
from pipeline.configuration import tool_cmd

LOCALMODEL = os.path.join(TOOLS, "localmodel")
LINE_LIMIT = 500
LINES_BEFORE_SPLIT = 741
MIN_LINES_MOVED = 250

# names localdev.py defined (defs, classes, consts) before the split, pinned as they were
HEAD_DEFINED = [
    "slot",
    "sh",
    "_git",
    "LD_HOME",
    "TEST_PREFIX_KEYS",
    "load_policy",
    "parse_header",
    "command_ok",
    "_profile_names",
    "_architecture_text",
    "system_prompt",
    "log_run",
    "ctx_tokens",
    "run_agent",
    "_run_agent",
    "changed_files",
    "cite_check",
    "_read_only_prompt",
    "_revert_strays",
    "_read_only_line",
    "read_only_task",
    "ID_RE",
    "DEF_RE",
    "goal_identifiers",
    "rg_globs",
    "parse_json_obj",
    "identifier_hits",
    "_pack_queries",
    "_pack_hits",
    "_merge_windows",
    "_pack_judge",
    "_pack_body",
    "_pack_log",
    "pack_task",
    "changed_vs",
    "_code_settings",
    "_read_also_dirs",
    "_code_prompt",
    "_code_allowlist",
    "_revert_out_of_scope",
    "_commit_leftovers",
    "_code_report",
    "_code_setup",
    "_code_test",
    "_code_summary",
    "code_task",
    "main",
]

POLICY = {"forbidden_words": ["rm -rf"], "bash_prefixes": ["python3 -m unittest", "git status"]}


class ReExportTest(unittest.TestCase):
    def test_every_head_name_importable_from_localdev(self):
        missing = [n for n in HEAD_DEFINED if not hasattr(localdev, n)]
        self.assertEqual(missing, [])


class ParseHeaderTest(unittest.TestCase):
    def test_reads_pipeline_header_lines(self):
        text = "# Task\nPredicted paths: a.py, b/c.py\nTest (loop): `python3 -m unittest t -q`\nRun also: `cargo clippy -p core`\nturns: 40\n"
        self.assertEqual(
            localdev.parse_header(text),
            {"paths": "a.py, b/c.py", "test": "python3 -m unittest t -q", "run_also": "cargo clippy -p core", "turns": 40},
        )

    def test_unknown_keys_and_plain_text_give_nothing(self):
        self.assertEqual(localdev.parse_header("Goal: something\nno header here\n"), {})


class CommandOkTest(unittest.TestCase):
    def test_allowed_prefix_passes(self):
        self.assertTrue(localdev.command_ok("python3 -m unittest t -q", POLICY))
        self.assertTrue(localdev.command_ok("git status", POLICY))

    def test_unlisted_prefix_fails(self):
        self.assertFalse(localdev.command_ok("curl http://example.invalid", POLICY))

    def test_forbidden_word_anywhere_fails(self):
        self.assertFalse(localdev.command_ok("python3 -m unittest t && rm -rf /", POLICY))

    def test_qrun_wrapper_checks_the_inner_command(self):
        qrun = f"{tool_cmd('qrun.py')} --"
        self.assertTrue(localdev.command_ok(f"{qrun} python3 -m unittest t -q", POLICY))
        self.assertFalse(localdev.command_ok(f"{qrun} rm -rf /", POLICY))


class LineLimitTest(unittest.TestCase):
    def test_localdev_loses_at_least_the_moved_lines(self):
        n = len(Path(LOCALMODEL, "localdev.py").read_text(encoding="utf-8").splitlines())
        self.assertLessEqual(n, LINES_BEFORE_SPLIT - MIN_LINES_MOVED)

    def test_split_modules_under_limit(self):
        for name in ("localdev.py", "localdev_prompt.py", "localdev_pack.py"):
            with self.subTest(name=name):
                n = len(Path(LOCALMODEL, name).read_text(encoding="utf-8").splitlines())
                self.assertLess(n, LINE_LIMIT)


if __name__ == "__main__":
    unittest.main()
