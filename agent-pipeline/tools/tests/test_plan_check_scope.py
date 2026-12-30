"""plan_check_scope.check_done_scope: a Done line that bans touching tests, while a Goal or another Done line asks to remove, delete or edit them, is a `test-scope:` error. check_new_rules runs it."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_scope, plan_check_task
from pipeline.plan_problem import ERROR, WARN, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
BAN = "Done: tests are untouchable."


class DoneScopeTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def task(self, body):
        Path(self.d, TID + ".md").write_text(f"# T\n{body}", encoding="utf-8")
        return plan_check_scope.check_done_scope(self.d, TID)

    def test_ban_with_goal_to_remove_tests_is_error(self):
        probs = self.task(f"Goal: remove the old tests in test_widget.py.\n{BAN}\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("test-scope:"))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_ban_with_done_that_deletes_test_function_is_error(self):
        probs = self.task(f"Done: delete test_old_widget.\n{BAN}\n")
        self.assertEqual(len(probs), 1)

    def test_ban_with_done_that_edits_tests_is_error(self):
        probs = self.task("Done: edit the tests in test_widget.py to match.\nDone: do not edit tests.\n")
        self.assertEqual(len(probs), 1)

    def test_decoy_existing_tests_still_pass_is_clean(self):
        probs = self.task("Goal: add a helper.\nDone: existing tests still pass.\n")
        self.assertEqual(probs, [])

    def test_ban_alone_without_ask_is_clean(self):
        probs = self.task(f"Goal: add a helper.\n{BAN}\n")
        self.assertEqual(probs, [])

    def test_ask_without_ban_is_clean(self):
        probs = self.task("Goal: remove the old tests.\nDone: the module imports.\n")
        self.assertEqual(probs, [])

    def test_ban_line_is_not_its_own_ask(self):
        probs = self.task("Goal: add a helper.\nDone: do not edit tests.\n")
        self.assertEqual(probs, [])


class ExitClauseTest(unittest.TestCase):
    STEPS = "Goal: write the quickstart: `prepare_repo.py --check`, then the write run.\n"

    def probs(self, body):
        d = tracked_mkdtemp()
        Path(d, TID + ".md").write_text(f"# T\n{body}\n", encoding="utf-8")
        return [p for p in plan_check_task.check_new_rules(d, TID, d) if p.startswith("exit-clause:")]

    def test_exit_0_of_all_steps_over_a_prepare_check_is_a_warning(self):
        for done in ("Done: C1 the text exists\nC2: all no-model steps exit 0", "Done: every step exits with code 0.", "Done: each command exits 0"):
            with self.subTest(done):
                (prob,) = self.probs(self.STEPS + done)
                self.assertEqual(Problem.parse(prob).level, WARN)

    def test_named_exception_or_no_such_step_is_clean(self):
        for body in (
            self.STEPS + "Done: every step exits 0 except the first prepare-repo check, which exits 1.",
            self.STEPS + "Done: the write run exits 0.",
            "Goal: a script.\nDone: all steps exit 0.",
        ):
            with self.subTest(body):
                self.assertEqual(self.probs(body), [])


class NewRulesWiringTest(unittest.TestCase):
    def test_check_new_rules_reports_contradictory_test_scope(self):
        d = tracked_mkdtemp()
        repo = tracked_mkdtemp()
        Path(repo, "pipeline.json").write_text(json.dumps({}), encoding="utf-8")
        Path(d, TID + ".md").write_text(f"# T\nGoal: remove the old tests.\n{BAN}\n", encoding="utf-8")
        probs = plan_check_task.check_new_rules(d, TID, repo)
        self.assertTrue(any(p.startswith("test-scope:") for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
