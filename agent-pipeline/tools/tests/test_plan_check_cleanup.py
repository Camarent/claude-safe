"""plan_check_scope.check_cleanup_test: a task whose title or Goal names cleanup, dead code or stale needs a Test line running the docs link check and a lead-verified dead-code scan. check_new_rules runs it."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_scope, plan_check_task
from pipeline.configuration import DOCS_LINKS_CMD_KEY, project
from pipeline.plan_problem import ERROR, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
DOCS = "scripts/dev.sh links"
SCAN = "scripts/dev.sh dead # lead-verified"
PASS_TESTS = f"Test: scripts/dev.sh pytest x.py\nTest: {DOCS}\nTest: {SCAN}\n"


def _cleanup_repo():
    repo = tracked_mkdtemp()
    Path(repo, "pipeline.json").write_text(json.dumps({DOCS_LINKS_CMD_KEY: DOCS}), encoding="utf-8")
    return repo


class CleanupTestTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.repo = _cleanup_repo()

    def task(self, body):
        Path(self.d, TID + ".md").write_text(f"# T\n{body}", encoding="utf-8")
        return plan_check_scope.check_cleanup_test(self.d, TID, self.repo, plan_check_task.is_lead_verified)

    def test_cleanup_title_without_parts_is_error(self):
        Path(self.d, TID + ".md").write_text("# task-1: Cleanup old widgets\nGoal: add a helper.\nTest: scripts/dev.sh pytest x.py\n", encoding="utf-8")
        probs = plan_check_scope.check_cleanup_test(self.d, TID, self.repo, plan_check_task.is_lead_verified)
        self.assertEqual(len(probs), 2)

    def test_cleanup_goal_with_docs_and_lead_scan_is_clean(self):
        self.assertEqual(self.task(f"Goal: remove dead code.\n{PASS_TESTS}"), [])

    def test_cleanup_goal_without_docs_link_is_error(self):
        probs = self.task(f"Goal: remove dead code.\nTest: scripts/dev.sh pytest x.py\nTest: {SCAN}\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("docs link check", probs[0])
        self.assertTrue(probs[0].startswith("cleanup-test:"))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_cleanup_without_lead_verified_scan_is_error(self):
        probs = self.task(f"Goal: drop stale helpers.\nTest: {DOCS}\nTest: scripts/dev.sh dead\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("dead-code scan", probs[0])

    def test_cleanup_without_any_part_gives_two_errors(self):
        probs = self.task("Goal: clean up the module.\nTest: scripts/dev.sh pytest x.py\n")
        self.assertEqual(len(probs), 2)

    def test_non_cleanup_task_gives_none(self):
        probs = self.task("Goal: add a helper.\nTest: scripts/dev.sh pytest x.py\n")
        self.assertEqual(probs, [])

    def test_decoy_stale_word_in_done_is_not_cleanup(self):
        probs = self.task("Goal: add a helper.\nDone: the stale cache is refreshed.\nTest: scripts/dev.sh pytest x.py\n")
        self.assertEqual(probs, [])

    def test_docs_check_is_skipped_when_project_sets_no_command(self):
        Path(self.repo, "pipeline.json").write_text(json.dumps({DOCS_LINKS_CMD_KEY: ""}), encoding="utf-8")
        self.assertFalse(project(self.repo).get(DOCS_LINKS_CMD_KEY))
        probs = self.task(f"Goal: remove dead code.\nTest: {SCAN}\n")
        self.assertEqual(probs, [])


class CleanupWiringTest(unittest.TestCase):
    def test_check_new_rules_reports_missing_cleanup_test_parts(self):
        d = tracked_mkdtemp()
        repo = _cleanup_repo()
        Path(d, TID + ".md").write_text("# T\nGoal: remove dead code.\nTest: scripts/dev.sh pytest x.py\n", encoding="utf-8")
        probs = plan_check_task.check_new_rules(d, TID, repo)
        self.assertTrue(any(p.startswith("cleanup-test:") for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
