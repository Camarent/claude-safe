"""plan check `scope-boundary:` advisory: a code task whose Pattern file is a nearby shared module outside its Predicted paths, with no boundary wording."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_problem, plan_rules_scope
from pipeline.configuration import SCOPE_WARN_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
SHARED = "src/shared.py"
OWN = "src/own.py"
BASE = f"Type: code\nPredicted paths: {OWN}\nPattern: {SHARED} load_shared\nGoal: add the flag to {OWN}.\nDone: C1: the flag is set.\n"


class ScopeBoundaryRuleTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        for rel in (SHARED, OWN, "tests/test_shared.py", "docs/guide.md", "notes.md"):
            Path(self.root, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.root, rel).write_text("x = 1\n", encoding="utf-8")

    def run_rule(self, text, repo=None):
        Path(self.d, TID + ".md").write_text(f"# {TID}: title\n{text}", encoding="utf-8")
        return plan_rules_scope.check_scope_boundary(self.d, TID, self.root if repo is None else repo)

    def test_shared_module_outside_predicted_paths_is_flagged_with_the_scope_line(self):
        got = self.run_rule(BASE)
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(f"{SCOPE_WARN_PREFIX} {TID}:"), got)
        self.assertIn(SHARED, got[0])
        self.assertIn(f"Scope: {OWN} only, do not touch {SHARED}", got[0])
        self.assertEqual(plan_check.errors_of(got), [])  # advisory: never fails the check

    def test_no_warning_for_a_predicted_pattern_file_a_new_file_a_test_a_docs_file_or_a_non_code_task(self):
        cases = {
            "pattern file is predicted": BASE.replace(f"Predicted paths: {OWN}", f"Predicted paths: {OWN}, {SHARED}"),
            "pattern file is a new file": BASE.replace(SHARED, "src/new_module.py"),
            "pattern file is a test": BASE.replace(SHARED, "tests/test_shared.py"),
            "pattern file is docs": BASE.replace(SHARED, "docs/guide.md"),
            "pattern file is a markdown note": BASE.replace(SHARED, "notes.md"),
            "task type is report": BASE.replace("Type: code", "Type: report"),
            "task type is research": BASE.replace("Type: code", "Type: research"),
            "boundary wording: do not touch": BASE.replace("Goal: add", f"Goal: do not touch {SHARED}; add"),
            "boundary wording: Scope line": BASE + f"Scope: {OWN} only, do not touch {SHARED}\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(self.run_rule(text), [])

    def test_no_repo_means_no_check(self):
        self.assertEqual(self.run_rule(BASE, repo=""), [])

    def test_check_stage_reaches_the_rule(self):
        Path(self.root, "pipeline.json").write_text(json.dumps({}), encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        Path(self.d, "TASKS.md").write_text(f"## Tasks\n- [ ] {TID} stage - owner: haiku - review: wave W1, haiku\n", encoding="utf-8")
        Path(self.d, TID + ".md").write_text(f"# {TID}\n{BASE}", encoding="utf-8")
        probs = plan_check_stage.check_stage(self.d, repo=self.root)[1]
        self.assertTrue(any(p.startswith(SCOPE_WARN_PREFIX) and f"{TID}:" in p for p in probs), probs)

    def test_the_kind_is_a_warning_in_the_problem_registry(self):
        self.assertEqual(plan_problem.Problem.parse(f"{SCOPE_WARN_PREFIX} {TID}: x").level, plan_problem.WARN)


if __name__ == "__main__":
    unittest.main()
