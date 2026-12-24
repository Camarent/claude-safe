"""vibe_confine split (task-19, part B): the recursive-grep rewrite group moved from pipeline.vibe_confine to pipeline.vibe_confine_rules.
The cd rules moved from pipeline.vibe_confine to pipeline.vibe_cd (MOVED_CD_NAMES).

Pure move: every name vibe_confine had is still importable from it (re-exported), the moved group keeps its
behaviour (pins on the rewrite of a recursive grep, the operand mapping and the grep word split), and both
modules stay under 500 lines.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import vibe_cd, vibe_confine, vibe_confine_rules, vibe_log

MOVED_LOG_NAMES = (
    "CALLS_LOG",
    "BLOCKED_LOG",
    "_append",
    "_rows",
    "_record_call",
    "_record_blocked",
    "_log_blocked",
    "_refused_before",
    "refused_calls",
    "stop_reason",
)
MOVED_CONSTANTS = (
    "RECURSIVE_GREPS",
    "RECURSIVE_OPT_RE",
    "REDIRECT_WORD_RE",
    "GREP_VALUE_LETTERS",
    "GREP_VALUE_LONG",
    "DEV_NULL",
    "CD_SEGMENT_RE",
    "CD_JOINERS",
)
MOVED_FUNCTIONS = (
    "_under",
    "_grep_parts",
    "_without_recursion",
    "_all_files",
    "_relative_operand",
    "_rewrite_segment",
    "_relative_forms",
    "_apply_edits",
    "_same_words",
    "_cd_to_cwd",
    "rewrite_command",
)
MOVED_CD_NAMES = (
    "_cd_dir",
    "_segment_cwds",
    "_stage_dir",
    "_cd_target",
    "_cd_reason",
    "CD_NAMES",
    "SHELL_DIR_RE",
    "BELOW_SHELL_RE",
    "PIPE_OPS",
    "GLOB_OR_BRACE_RE",
)
KEPT_IN_VIBE_CONFINE = ("check", "hook_main", "_bash_reason", "_write_reason", "_recursive_reason", "PATH_KEYS", "PIPELINE_READ_DIRS", "REPORT_ARG")


class VibeConfineSplitTest(unittest.TestCase):
    def test_every_name_is_still_importable_from_vibe_confine(self):
        for name in MOVED_CONSTANTS + MOVED_FUNCTIONS + KEPT_IN_VIBE_CONFINE:
            with self.subTest(name):
                self.assertTrue(hasattr(vibe_confine, name), name)

    def test_moved_names_are_the_same_objects_in_the_rules_module(self):
        for name in MOVED_CONSTANTS + MOVED_FUNCTIONS:
            with self.subTest(name):
                self.assertIs(getattr(vibe_confine, name), getattr(vibe_confine_rules, name))

    def test_moved_cd_names_are_the_same_objects_in_the_cd_module(self):
        for name in MOVED_CD_NAMES:
            with self.subTest(name):
                self.assertIs(getattr(vibe_confine, name), getattr(vibe_cd, name))

    def test_grep_word_split_is_unchanged(self):
        self.assertEqual(vibe_confine._grep_parts(["grep", "-rn", "foo", "src"]), (["src"], ["-rn"]))

    def test_absolute_operand_under_the_worktree_becomes_relative_unchanged(self):
        self.assertEqual(vibe_confine._relative_operand("/w/wt/docs/a.md", "/w/wt"), "docs/a.md")

    def test_recursive_grep_over_a_file_is_rewritten_unchanged(self):
        with tempfile.TemporaryDirectory() as wt:
            target = os.path.join(wt, "a.md")
            Path(target).write_text("foo\n", encoding="utf-8")
            self.assertEqual(vibe_confine.rewrite_command(f"grep -rn foo {target}", wt), "grep -n foo a.md")

    def test_log_and_state_names_are_still_importable_from_vibe_confine(self):
        for name in MOVED_LOG_NAMES:
            with self.subTest(name):
                self.assertTrue(hasattr(vibe_confine, name), name)

    def test_moved_log_names_are_the_same_objects_in_the_log_module(self):
        for name in MOVED_LOG_NAMES:
            with self.subTest(name):
                self.assertIs(getattr(vibe_confine, name), getattr(vibe_log, name))

    def test_log_module_does_not_import_vibe_confine(self):
        source = (Path(TOOLS) / "pipeline" / "vibe_log.py").read_text(encoding="utf-8")
        self.assertNotIn("vibe_confine", source)

    def test_both_modules_stay_under_500_lines(self):
        for path in (
            Path(TOOLS) / "pipeline" / "vibe_confine.py",
            Path(TOOLS) / "pipeline" / "vibe_confine_rules.py",
            Path(TOOLS) / "pipeline" / "vibe_cd.py",
            Path(TOOLS) / "pipeline" / "vibe_brace.py",
        ):
            with self.subTest(path.name):
                self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 500)


if __name__ == "__main__":
    unittest.main()
