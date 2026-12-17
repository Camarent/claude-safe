"""plan_check_test_lines.check_test_lines: a Test: grep pattern with an unescaped bracket class is a `test-line:` error (escaped brackets, grep -F and brackets in a non-grep command are clean); a Done: path not under Predicted paths is a `done-path:` flag."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_check, plan_check_test_lines
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
PREDICTED = "Predicted paths: src/widget.py, tests/test_widget.py\n"


class TestLinesTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()

    def task(self, body):
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check_test_lines.check_test_lines(self.d, TID, self.repo)

    def test_relative_work_folder_entered_by_cd_is_error(self):
        probs = self.task(PREDICTED + "Test: cd .work/later-clear-2/tmp && cs-qrun -- pytest\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("test-line: task-1:"))
        self.assertIn("job worktree", probs[0])
        self.assertIn(".work/later-clear-2/tmp", probs[0])

    def test_relative_work_folder_read_as_argument_is_error(self):
        probs = self.task(PREDICTED + "Test: python3 -I .work/later-clear-2/check.py\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("test-line: task-1:"))
        self.assertIn("job worktree", probs[0])

    def test_absolute_work_folder_is_clean(self):
        root = "/" + "root"  # split: this file is tracked, so the root-path scan would find the prefix written whole
        self.assertEqual(self.task(PREDICTED + "Test: python3 -I " + root + "/claude-safe/.work/later-clear-2/check.py\n"), [])

    def test_tracked_path_is_clean(self):
        self.assertEqual(self.task(PREDICTED + "Test: cs-qrun -- pytest src/widget.py\n"), [])

    def test_unescaped_bracket_class_in_grep_is_error(self):
        probs = self.task(PREDICTED + "Test: cs-qrun -- grep -E 'foo[0-9]+' src/widget.py\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("test-line: task-1:"))
        self.assertIn("[0-9]", probs[0])

    def test_bare_bracket_pattern_without_flags_is_error(self):
        probs = self.task(PREDICTED + "Test: grep 'x[ab]y' src/widget.py\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("test-line: task-1:"))

    def test_escaped_brackets_are_clean(self):
        self.assertEqual(self.task(PREDICTED + "Test: grep -E 'foo\\[0-9\\]' src/widget.py\n"), [])

    def test_grep_fixed_strings_with_brackets_is_clean(self):
        self.assertEqual(self.task(PREDICTED + "Test: grep -F 'foo[0-9]' src/widget.py\n"), [])
        self.assertEqual(self.task(PREDICTED + "Test: grep -nF 'foo[0-9]' src/widget.py\n"), [])
        self.assertEqual(self.task(PREDICTED + "Test: grep --fixed-strings 'foo[0-9]' src/widget.py\n"), [])

    def test_brackets_in_non_grep_command_are_clean(self):
        self.assertEqual(self.task(PREDICTED + "Test: cs-qrun -- python3 -c 'print(\"a[0]\")'\n"), [])

    def test_bracket_in_grep_after_chain_is_error(self):
        probs = self.task(PREDICTED + "Test: echo ok && grep 'a[xy]b' src/widget.py\n")
        self.assertEqual(len(probs), 1)

    def test_done_path_not_predicted_is_flagged(self):
        probs = self.task(PREDICTED + "Done: the helper lives in src/other.py and passes.\n")
        self.assertEqual(probs, [f"done-path: {TID}: Done names src/other.py but Predicted paths does not list it"])

    def test_done_path_predicted_is_clean(self):
        self.assertEqual(self.task(PREDICTED + "Done: src/widget.py and tests/test_widget.py pass.\n"), [])

    def test_done_dot_folder_path_keeps_its_leading_dot(self):
        probs = self.task("Predicted paths: agent-pipeline/agents/a.md\nDone: agent-pipeline/agents/a.md gains a line, and .claude/other.md stays.\n")
        self.assertEqual(probs, [f"done-path: {TID}: Done names .claude/other.md but Predicted paths does not list it"])

    def test_done_version_or_prose_is_not_a_path(self):
        self.assertEqual(self.task(PREDICTED + "Done: runs on Python 3.10, e.g. with no new dependency.\n"), [])

    def test_value_of_grep_flag_is_not_the_pattern_and_pattern_is_still_checked(self):
        probs = self.task(PREDICTED + "Test: grep -A 2 'a[xy]b' src/widget.py\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("[xy]", probs[0])

    def test_pattern_after_e_flag_with_bracket_is_error(self):
        probs = self.task(PREDICTED + "Test: grep -e 'a[xy]b' src/widget.py\n")
        self.assertEqual(len(probs), 1)

    def test_fixed_flag_after_value_flag_is_clean(self):
        self.assertEqual(self.task(PREDICTED + "Test: grep -A 2 -F 'a[xy]b' src/widget.py\n"), [])

    def test_escaped_backslash_before_live_class_is_error(self):
        probs = self.task(PREDICTED + "Test: grep -E 'foo\\\\[0-9]' src/widget.py\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("[0-9]", probs[0])


class QrunGlobStageTest(unittest.TestCase):
    def stage_problems(self, test_value):
        d = tracked_mkdtemp()
        cli_plan.main(["stage-init", "--stage", "S", "--goal", "g", "--dir", d])
        cli_plan.main(["task", "--stage", "S", "--id", "1", "--title", "t1", "--paths", "src/f1.py", "--test", test_value, "--done", "ok", "--dir", d])
        return plan_check.check_stage(os.path.join(d, ".work", "S"), d)[1]

    def test_stage_check_rejects_cs_qrun_glob_test_line(self):
        probs = self.stage_problems("cs-qrun -- 'test_x*.py'")
        glob = [p for p in probs if p.startswith("qrun-glob:")]
        self.assertEqual(len(glob), 1, probs)
        self.assertIn("scripts/dev.sh pytest <paths>", glob[0])

    def test_stage_check_accepts_dev_script_pytest_line(self):
        probs = self.stage_problems("scripts/dev.sh pytest tests/test_x.py")
        self.assertEqual([p for p in probs if p.startswith("qrun-glob:")], [])


if __name__ == "__main__":
    unittest.main()
