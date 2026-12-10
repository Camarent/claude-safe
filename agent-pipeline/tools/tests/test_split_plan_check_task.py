"""Split of pipeline/plan_check_task.py: every name the old module had is still importable from it; the affected-pin group (AFFECTED_PIN_CAP, CLI_ADD_RE, TEST_FILE_RE, SKIP_DIRS, CREATE_RE, _created_names, _test_files, _runs_test, _pin_names, _test_pin_warnings, _cli_pin_warning and check_affected_pins) lives in pipeline/plan_check_task_rules.py and is the same object there; both modules stay under 500 lines; the moved group keeps its behaviour on fixtures."""

import os
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import plan_check_task, plan_check_task_rules
from pipeline.configuration.pipeline_src import pipeline_src_dir
from tests.support.tmpdirs import tracked_mkdtemp

PKG = os.path.join(TOOLS, "pipeline")

# Every public or private name the module defined before the split (plan_check and plan_toolcmd import some of them).
NAMES_BEFORE_SPLIT = [
    "_lint",
    "ANCHOR_RE",
    "_workspace",
    "_work_root",
    "_in_work_root",
    "repo_of",
    "_repo_root",
    "TEST_FILE_RE",
    "SYMBOL_RE",
    "SKIP_DIRS",
    "_task_symbols",
    "_unplanned_test_files",
    "check_test_refs",
    "check_test_globs",
    "AFFECTED_PATH_RE",
    "_basename_in_repo",
    "check_affected_missing",
    "AFFECTED_PIN_CAP",
    "CLI_ADD_RE",
    "_test_files",
    "_runs_test",
    "_pin_names",
    "_test_pin_warnings",
    "_cli_pin_warning",
    "check_affected_pins",
    "CREATE_RE",
    "_created_names",
    "_exists_hit",
    "check_exists",
    "CITE_LINE_FIELDS",
    "_in_tree",
    "_short_msg",
    "_field_cites",
    "_in_tree_msg",
    "check_cite_exists",
    "check_test_commands",
    "LEAD_MARK",
    "_CODE_SPAN",
    "_marked",
    "is_lead_verified",
    "lead_verified_lines",
    "check_test_quoting",
    "check_git_paths",
    "check_denied_commands",
    "MAX_WARNINGS",
    "WARN_COUNT_RE",
    "check_warning_count",
    "PATH_FIELD_RE",
    "_repo_prefixed",
    "check_repo_prefix",
    "WORK_OUTPUT_RE",
    "RELATIVE_WORK_RE",
    "check_work_paths",
    "_suffix_matches",
    "_resolve_short",
    "check_refs",
]

# The affected-pin group that moved to plan_check_task_rules.
MOVED_TO_RULES = [
    "TEST_FILE_RE",
    "SKIP_DIRS",
    "AFFECTED_PIN_CAP",
    "CLI_ADD_RE",
    "_test_files",
    "_runs_test",
    "_pin_names",
    "_test_pin_warnings",
    "_cli_pin_warning",
    "check_affected_pins",
    "CREATE_RE",
    "_created_names",
]

TID = "task-1"
DECOY = "test_decoy.py"


class SplitPlanCheckTaskTest(unittest.TestCase):
    def test_every_name_before_the_split_is_importable(self):
        missing = [n for n in NAMES_BEFORE_SPLIT if not hasattr(plan_check_task, n)]
        self.assertEqual(missing, [])

    def test_moved_names_are_the_same_object_in_the_new_module(self):
        for name in MOVED_TO_RULES:
            with self.subTest(name=name):
                self.assertIs(getattr(plan_check_task, name), getattr(plan_check_task_rules, name))

    def test_both_modules_stay_under_500_lines(self):
        for name in ("plan_check_task.py", "plan_check_task_rules.py"):
            with self.subTest(module=name), open(os.path.join(PKG, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), 500)


class AffectedPinRulesBehaviourTest(unittest.TestCase):
    """Behaviour pins on the moved affected-pin group, through plan_check_task."""

    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        tests = pipeline_src_dir(Path(self.repo)) / "tools" / "tests"
        tests.mkdir(parents=True)
        (tests / DECOY).write_text("# pins src/widget_out.py\nfrom pipeline import widget_out\n", encoding="utf-8")

    def test_check_affected_pins_warns_on_a_pinned_output_nobody_runs(self):
        Path(self.d, TID + ".md").write_text("Predicted paths: src/widget_out.py\nOutputs: src/widget_out.py\n", encoding="utf-8")
        probs = plan_check_task.check_affected_pins(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("affected-pin:"))
        self.assertIn(DECOY, probs[0])

    def test_created_names_takes_backticked_and_path_words(self):
        names = plan_check_task._created_names("Goal: add `widget_out` and new src/gizmo.py\n")
        self.assertEqual(names, {"widget_out", "src/gizmo.py"})

    def test_cli_pin_warning_names_the_flag_without_an_affected_test(self):
        probs = plan_check_task._cli_pin_warning("Goal: add the --override flag.\n", [], TID)
        self.assertEqual(len(probs), 1)
        self.assertIn("--override", probs[0])

    def test_runs_test_matches_path_bare_name_and_glob(self):
        self.assertTrue(plan_check_task._runs_test("tests/test_a.py", ["test_a.py"]))
        self.assertTrue(plan_check_task._runs_test("tests/test_a.py", ["test_*.py"]))
        self.assertFalse(plan_check_task._runs_test("tests/test_a.py", ["other.py"]))


if __name__ == "__main__":
    unittest.main()
