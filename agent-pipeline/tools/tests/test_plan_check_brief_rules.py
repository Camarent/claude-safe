"""plan.py check rules for briefs: absolute main-checkout Test paths, nested-repo paths in dev tasks."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brieflint
from pipeline import plan_check_stage, plan_check_task, plan_rules
from pipeline.configuration import TOOLS_DIR
from support.gitrepo import git


class BriefRules(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_check_stage_rejects_main_checkout_test_path(self):
        self.write("TASKS.md", "## Tasks\n- [ ] task-1 one - owner: haiku - review: task\n\n## Graph\nGraph: depends\n")
        self.write("task-1.md", f"Predicted paths: src/a.py\nTest: python3 -I {TOOLS_DIR}/qrun.py -- node --test {self.root}/src/a.test.js\n")
        _, probs = plan_check_stage.check_stage(self.d, repo=self.root)
        self.assertTrue(any(p.startswith("task-1:") and "main checkout" in p for p in probs), probs)

    def test_dev_task_nested_repo_path_rejected(self):
        self.write("t1.md", "Predicted paths: workspace/course/a.py\n")
        probs = plan_rules.check_nested_repo_paths(self.d, "t1", None, "workspace/")
        self.assertEqual(len(probs), 1)
        self.assertIn("t1: Predicted path workspace/course/a.py is in a nested repo", probs[0])

    def test_nested_repo_path_allowed_when_rule_off(self):
        self.write("t1.md", "Predicted paths: workspace/course/a.py\n")
        self.assertEqual(plan_rules.check_nested_repo_paths(self.d, "t1"), [])

    def test_dev_task_nested_repo_course_path_allowed(self):
        os.makedirs(os.path.join(self.root, "workspace", "course", ".git"))
        self.write("t1.md", "Predicted paths: workspace/course/a.py\n")
        self.assertEqual(plan_rules.check_nested_repo_paths(self.d, "t1", self.root, "workspace/"), [])

    def test_lead_step_course_path_allowed(self):
        self.write("t1.md", "owner: ops\nPredicted paths: workspace/course/a.py\n")
        self.assertEqual(plan_rules.check_nested_repo_paths(self.d, "t1", None, "workspace/"), [])

    def test_repo_path_not_course(self):
        self.write("t1.md", "Predicted paths: src/workspace.py\n")
        self.assertEqual(plan_rules.check_nested_repo_paths(self.d, "t1", None, "workspace/"), [])


class NewTestFileRun(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_new_test_file_not_in_test_line_is_rejected(self):
        self.write("t1.md", "Predicted paths: tests/test_new.py\nTest: python3 -I run.py other.py\n")
        probs = plan_rules.check_new_test_run(self.d, "t1", self.root)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("test-run: t1: new test file tests/test_new.py"), probs)

    def test_new_test_file_named_by_path_passes(self):
        self.write("t1.md", "Predicted paths: tests/test_new.py\nTest: python3 -I run.py tests/test_new.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_new_test_file_named_by_trailing_name_passes(self):
        self.write("t1.md", "Predicted paths: tests/test_new.py\nTest: scripts/dev.sh test test_new.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_new_test_file_covered_by_glob_passes(self):
        self.write("t1.md", "Predicted paths: tests/test_new.py\nTest: python3 -I run.py tests/test_*.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_new_test_file_named_in_second_test_line_passes(self):
        self.write("t1.md", "Predicted paths: tests/test_new.py\nTest: python3 -I run.py other.py\nTest: python3 -I run.py tests/test_new.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_existing_test_file_in_predicted_not_required(self):
        os.makedirs(os.path.join(self.root, "tests"))
        with open(os.path.join(self.root, "tests", "test_old.py"), "w", encoding="utf-8") as f:
            f.write("")
        self.write("t1.md", "Predicted paths: tests/test_old.py\nTest: python3 -I run.py other.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_new_test_file_in_outputs_is_checked(self):
        self.write("t1.md", "Outputs: tests/test_out.py\nTest: python3 -I run.py other.py\n")
        probs = plan_rules.check_new_test_run(self.d, "t1", self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn("tests/test_out.py", probs[0])

    def test_rule_off_without_repo(self):
        self.write("t1.md", "Predicted paths: tests/test_new.py\nTest: python3 -I run.py other.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", None), [])

    def test_deleted_test_file_listed_in_predicted_is_not_a_new_file(self):
        self.write(
            "t1.md",
            "Goal: clean up the stale test.\nPredicted paths: tests/test_old.py\nTest: python3 -I run.py other.py\nDone: C1: delete tests/test_old.py\n",
        )
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_deleted_test_named_by_bare_name_passes(self):
        self.write(
            "t1.md", "Goal: clean up the stale test.\nPredicted paths: tests/test_old.py\nTest: python3 -I run.py other.py\nDone: C1: delete test_old.py.\n"
        )
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_deleted_module_and_its_test_passes(self):
        self.write(
            "t1.md",
            "Goal: drop the old module.\nPredicted paths: pkg/old.py, tests/test_old.py\nTest: python3 -I run.py other.py\nDone: C1: delete pkg/old.py and its test tests/test_old.py.\n",
        )
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_deleted_module_and_test_without_test_file_in_test_line_passes(self):
        self.write(
            "t1.md",
            "Goal: drop the old module.\nPredicted paths: pkg/old.py, tests/test_old.py\nTest: python3 -I run.py other.py\nDone: C1: delete pkg/old.py and tests/test_old.py\n",
        )
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_absence_check_in_done_marks_test_file_as_deleted(self):
        self.write("t1.md", "Predicted paths: tests/test_old.py\nTest: python3 -I run.py other.py\nDone: C1: test ! -e tests/test_old.py\n")
        self.assertEqual(plan_rules.check_new_test_run(self.d, "t1", self.root), [])

    def test_deleted_test_file_passes_check_stage(self):
        git(self.root, "init", "-q")  # a work tree, so the git-path rule passes; tests/test_old.py stays absent (the merge deletes it)
        self.write("TASKS.md", "## Tasks\n- [ ] task-1 one - owner: haiku - review: task\n\n## Graph\nGraph: depends\n")
        self.write(
            "task-1.md",
            "Goal: clean up the stale test.\nPredicted paths: tests/test_old.py\nTest: python3 -I run.py other.py\nDone: C1: delete tests/test_old.py\n",
        )
        count, probs = plan_check_stage.check_stage(self.d, repo=self.root)
        self.assertEqual(count, 1)  # the task was read: an unread task makes the check pass for nothing
        self.assertFalse(any("tests/test_old.py" in p for p in probs), probs)

    def test_renamed_test_file_target_is_still_checked(self):
        self.write(
            "t1.md",
            "Goal: rename the test.\nPredicted paths: tests/test_old.py, tests/test_new.py\nTest: python3 -I run.py other.py\nDone: C1: rename tests/test_old.py to tests/test_new.py\n",
        )
        probs = plan_rules.check_new_test_run(self.d, "t1", self.root)
        self.assertEqual(len(probs), 1)
        self.assertIn("tests/test_new.py", probs[0])
        self.assertNotIn("tests/test_old.py", probs[0])


BRIEF = "Files (only these): web/a.js\nLoop: python3 -I /root/.claude/tools/qrun.py -- node --test x\nDone: suite green. turns <= 25\n"


class PatternSymbolAnchor(unittest.TestCase):
    """brieflint: a `Pattern: path symbol` line anchors the brief without a line; a `path:line` anchor still holds."""

    def test_pattern_symbol_without_line_is_an_anchor(self):
        self.assertIsNone(brieflint._anchor_problem(BRIEF + "Pattern: web/a.js helper_x\n"))
        self.assertEqual(brieflint.lint(BRIEF + "Pattern: web/a.js helper_x\n"), [])

    def test_pattern_path_without_symbol_still_flagged(self):
        msg = brieflint._anchor_problem(BRIEF + "Pattern: web/a.js\n") or ""
        self.assertIn("`Pattern: web/a.js` has no line", msg)

    def test_pattern_symbol_next_line_is_not_the_symbol(self):
        # decoy: the path is alone on its Pattern line; the next field line is not its symbol
        self.assertIsNotNone(brieflint._anchor_problem(BRIEF + "Pattern: web/a.js\nDone: x\n"))

    def test_path_line_anchor_still_accepted(self):
        self.assertEqual(brieflint.lint(BRIEF + "Pattern: web/a.js:24\n"), [])


class PatternSymbolCite(unittest.TestCase):
    """plan_check_task.check_cite_exists: a Pattern naming a symbol is checked by the symbol in its own file, and a wrong line beside a symbol is no finding."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(os.path.join(self.repo, "src"))
        with open(os.path.join(self.repo, "src", "a.py"), "w", encoding="utf-8") as f:
            f.write("".join(f"line {i}\n" for i in range(1, 30)) + "def helper_x():\n    pass\n")
        with open(os.path.join(self.repo, "src", "b.py"), "w", encoding="utf-8") as f:
            f.write("def other_y():\n    pass\n")
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        patcher = mock.patch.object(shutil, "which", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, body):
        with open(os.path.join(self.d, "task-1.md"), "w", encoding="utf-8") as f:
            f.write(body)
        return plan_check_task.check_cite_exists(self.d, "task-1", self.repo, [{"id": "task-1", "depends": []}])

    def test_pattern_symbol_present_passes(self):
        self.assertEqual(self.check("# T\nGoal: parser\nPattern: src/a.py helper_x\nPredicted paths: src/a.py\n"), [])

    def test_pattern_symbol_absent_fails(self):
        probs = self.check("# T\nGoal: parser\nPattern: src/a.py helper_y\nPredicted paths: src/a.py\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("helper_y is not in src/a.py", probs[0])

    def test_pattern_symbol_in_other_file_fails(self):
        # decoy: other_y exists in src/b.py, not in the file the Pattern names
        probs = self.check("# T\nGoal: parser\nPattern: src/a.py other_y\nPredicted paths: src/a.py\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("other_y is not in src/a.py", probs[0])

    def test_pattern_symbol_of_absent_file_reported(self):
        probs = self.check("# T\nGoal: parser\nPattern: gone/x.py helper_x\nPredicted paths: src/a.py\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("cite-missing: gone/x.py", probs[0])

    def test_wrong_line_beside_symbol_in_done_is_no_finding(self):
        # helper_x sits at line 31; the cite says line 99, past the file's end: a symbol given makes the line no finding
        self.assertEqual(self.check("# T\nGoal: parser\nDone: `helper_x` src/a.py:99 holds\nPredicted paths: src/a.py\n"), [])

    def test_wrong_line_without_symbol_in_done_still_reported(self):
        # decoy: the same wrong line with no symbol; the file has 31 lines, so line 99 is past its end
        probs = self.check("# T\nGoal: parser\nDone: src/a.py:99 holds\nPredicted paths: src/a.py\n")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("has 31 lines", probs[0])


ARCHITECT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents", "architect.md")


class ArchitectBriefRules(unittest.TestCase):
    """architect.md carries the brief rules: each phrase must be present in that agent file, not in architect/*.md.

    Kept as rule-text checks: the agent prompt is the artifact under test and has no code path to call.
    """

    def setUp(self):
        with open(ARCHITECT, encoding="utf-8") as f:
            self.text = f.read()

    def test_grep_every_rule_present(self):
        self.assertIn("grep every", self.text.lower())

    def test_done_external_signal_rule_present(self):
        self.assertIn("what code must change", self.text)

    def test_predicted_paths_recommendation_present(self):
        self.assertIn("Predicted paths are a recommendation", self.text)

    def test_cite_missing_and_testban_named(self):
        self.assertIn("cite-missing:", self.text)
        self.assertIn("testban:", self.text)


if __name__ == "__main__":
    unittest.main()
