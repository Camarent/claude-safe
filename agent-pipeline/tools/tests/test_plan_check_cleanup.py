"""plan_check_scope.check_cleanup_test: a task whose title or Goal names cleanup, dead code or stale needs a Test line running the project's docs link check, when the project names one. check_new_rules runs it."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_scope, plan_check_task
from pipeline.configuration import DOCS_LINKS_CMD_KEY
from pipeline.plan_problem import ERROR, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
DOCS = "make links"


def _cleanup_repo(settings):
    repo = tracked_mkdtemp()
    Path(repo, "pipeline.local.json").write_text(json.dumps(settings), encoding="utf-8")
    return repo


class CleanupTestTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.repo = _cleanup_repo({DOCS_LINKS_CMD_KEY: DOCS})

    def task(self, body, title="T"):
        Path(self.d, TID + ".md").write_text(f"# {title}\n{body}", encoding="utf-8")
        return plan_check_scope.check_cleanup_test(self.d, TID, self.repo)

    def test_cleanup_title_without_docs_link_is_error(self):
        probs = self.task("Goal: add a helper.\nTest: make test\n", title="task-1: Cleanup old widgets")
        self.assertEqual(len(probs), 1)

    def test_cleanup_goal_with_docs_link_is_clean_without_a_dead_code_scan(self):
        self.assertEqual(self.task(f"Goal: remove dead code.\nTest: make test\nTest: {DOCS}\n"), [])

    def test_cleanup_goal_without_docs_link_is_error(self):
        probs = self.task("Goal: drop stale helpers.\nTest: make test\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("cleanup-test:"))
        self.assertIn(DOCS, probs[0])
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_non_cleanup_task_gives_none(self):
        self.assertEqual(self.task("Goal: add a helper.\nTest: make test\n"), [])

    def test_decoy_stale_word_in_done_is_not_cleanup(self):
        self.assertEqual(self.task("Goal: add a helper.\nDone: the stale cache is refreshed.\nTest: make test\n"), [])

    def test_project_without_a_links_command_gets_no_error(self):
        self.repo = _cleanup_repo({})
        self.assertEqual(self.task("Goal: fix stale cache entry on reload.\nTest: go test ./...\n"), [])


class CleanupWiringTest(unittest.TestCase):
    def test_check_new_rules_reports_a_missing_docs_link_check(self):
        d = tracked_mkdtemp()
        repo = _cleanup_repo({DOCS_LINKS_CMD_KEY: DOCS})
        Path(d, TID + ".md").write_text("# T\nGoal: remove dead code.\nTest: scripts/dev.sh pytest x.py\n", encoding="utf-8")
        probs = plan_check_task.check_new_rules(d, TID, repo)
        self.assertTrue(any(p.startswith("cleanup-test:") for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
