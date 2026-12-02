"""plan.py check rules for briefs: absolute main-checkout Test paths, nested-repo paths in dev tasks."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brieflint
from pipeline import plan_check, plan_rules
from pipeline.configuration import TOOLS_DIR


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
        self.write("TASKS.md", "## Tasks\n- [ ] task-1 one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: task-1\n")
        self.write("task-1.md", f"Predicted paths: src/a.py\nTest: python3 -I {TOOLS_DIR}/qrun.py -- node --test {self.root}/src/a.test.js\n")
        _, probs = plan_check.check_stage(self.d, repo=self.root)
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
    """plan_check.check_cite_exists: a Pattern naming a symbol is checked by the symbol in its own file, and a wrong line beside a symbol is no finding."""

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
        return plan_check.check_cite_exists(self.d, "task-1", self.repo, [{"id": "task-1", "depends": []}])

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
    """architect.md carries the brief rules: each phrase must be present in that agent file, not in architect/*.md."""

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
