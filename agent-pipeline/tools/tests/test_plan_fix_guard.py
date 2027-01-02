"""plan_fix_guard: a plan-fix round reports the Done: lines it changed, restores a Done: line the lead edited, and prints nothing for unchanged ones."""

import argparse
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files, plan_fix_guard, plan_run, util

FEATURE = "f"
FIRST = "task-1"
SECOND = "task-2"
NO_SESSIONS = SimpleNamespace(sess=[])  # the context of a plan run before any session: these tests mock the session
RULE_SENTENCE = "Do not rewrite a spec premise you did not verify, and keep lead edits."  # the fix-plan prompt sentence, pinned as text


def _task(tid, done) -> str:
    return f"# {tid}: title\nGoal: g\nWave: 1\nTest: t\nDone: {done}\nturns <= 40\n"


class PlanFixGuardTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.args = argparse.Namespace(dir=self.dir.name, feature=FEATURE)
        self.d = plan_files.feature_dir(self.args)
        os.makedirs(self.d)
        self._write(FIRST, "old one")
        self._write(SECOND, "old two")

    def _write(self, tid, done):
        util.write_text(os.path.join(self.d, f"{tid}.md"), _task(tid, done))

    def _done(self, tid) -> str:
        return util.read_text(os.path.join(self.d, f"{tid}.md"))

    def test_unchanged_done_lines_print_nothing(self):
        plan_fix_guard.save_state(self.d)
        snap = plan_fix_guard.snapshot(self.d)
        self.assertEqual(plan_fix_guard.diff(snap, self.d), [])
        self.assertEqual(plan_fix_guard.settle(snap, self.d), [])

    def test_round_change_is_reported(self):
        snap = plan_fix_guard.snapshot(self.d)
        self._write(SECOND, "new two")
        self.assertEqual(plan_fix_guard.diff(snap, self.d), [SECOND])
        self.assertEqual(plan_fix_guard.settle(snap, self.d), [f"plan-fix-changed: {SECOND}"])
        self.assertIn("Done: new two", self._done(SECOND))

    def test_lead_edit_is_restored_and_printed(self):
        plan_fix_guard.save_state(self.d)  # the driver writes the state when the plan is written
        self._write(FIRST, "lead edit")  # the lead edited it after that
        snap = plan_fix_guard.snapshot(self.d)
        self._write(FIRST, "round edit")  # the round rewrote the lead's line
        self.assertEqual(plan_fix_guard.settle(snap, self.d), [f"plan-fix-restored: {FIRST}"])
        self.assertIn("Done: lead edit", self._done(FIRST))
        self.assertIn("Goal: g", self._done(FIRST))  # only the Done: line is put back

    def test_lead_edit_untouched_by_round_prints_nothing(self):
        plan_fix_guard.save_state(self.d)
        self._write(FIRST, "lead edit")
        snap = plan_fix_guard.snapshot(self.d)
        self.assertEqual(plan_fix_guard.settle(snap, self.d), [])
        self.assertIn("Done: lead edit", self._done(FIRST))

    def test_round_that_raises_still_restores_lead_edit(self):
        plan_fix_guard.save_state(self.d)
        self._write(FIRST, "lead edit")
        printed = []
        with (
            mock.patch("builtins.print", side_effect=lambda *x, **k: printed.append(" ".join(map(str, x)))),
            self.assertRaises(RuntimeError),
            plan_run.plan_fix_round(self.args),
        ):
            self._write(FIRST, "round edit")
            raise RuntimeError("session failed")
        self.assertEqual(printed, [f"plan-fix-restored: {FIRST}"])
        self.assertIn("Done: lead edit", self._done(FIRST))

    def test_corrupt_state_file_does_not_crash_the_round(self):
        util.write_text(os.path.join(self.d, plan_fix_guard.PLAN_DONE_STATE_FILE), "{garbage")
        self._write(FIRST, "lead edit")
        snap = plan_fix_guard.snapshot(self.d)  # no crash: the corrupt state counts as no state
        self._write(FIRST, "round edit")
        self.assertEqual(plan_fix_guard.settle(snap, self.d), [f"plan-fix-changed: {FIRST}"])
        self.assertIn("Done: round edit", self._done(FIRST))
        self.assertEqual(set(plan_fix_guard._load_state(self.d)), {FIRST, SECOND})  # rewritten, valid JSON

    def _run_entry_point(self, call, rewrite):
        """-> (the extra text of each prompt, the printed lines): CALL runs with the session mocked to REWRITE the lead's Done: line."""
        plan_fix_guard.save_state(self.d)
        self._write(FIRST, "lead edit")
        prompts, printed = [], []
        with (
            mock.patch.object(plan_run, "session", side_effect=lambda *_: rewrite()),
            mock.patch.object(plan_run, "build_prompt", side_effect=lambda *args: prompts.append(args[3]) or "P"),  # (a, model, goal, extra)
            mock.patch.object(plan_run, "check_now", return_value=(2, [])),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch("builtins.print", side_effect=lambda *x: printed.append(" ".join(map(str, x)))),
        ):
            call()
        return prompts, printed

    def test_plan_fix_entry_point_restores_lead_edit_and_prompts_the_rule(self):
        prompts, printed = self._run_entry_point(
            lambda: plan_run._plan_fix(self.args, NO_SESSIONS, "sonnet", "goal", ["p1"]),
            lambda: self._write(FIRST, "round edit"),
        )
        self.assertEqual(printed, [f"plan-fix-restored: {FIRST}"])
        self.assertIn("Done: lead edit", self._done(FIRST))
        self.assertIn(RULE_SENTENCE, prompts[0])

    def test_review_fix_entry_point_restores_lead_edit_and_prompts_the_rule(self):
        prompts, printed = self._run_entry_point(
            lambda: plan_run.review_fix(self.args, NO_SESSIONS, "sonnet", "goal", "report.md"),
            lambda: self._write(FIRST, "round edit"),
        )
        self.assertEqual(printed, [f"plan-fix-restored: {FIRST}"])
        self.assertIn("Done: lead edit", self._done(FIRST))
        self.assertIn(RULE_SENTENCE, prompts[0])

    def test_testrun_fix_entry_point_restores_lead_edit_and_prompts_the_rule(self):
        prompts, printed = self._run_entry_point(
            lambda: plan_run.testrun_fix(self.args, NO_SESSIONS, "sonnet", "goal", ["t1"]),
            lambda: self._write(FIRST, "round edit"),
        )
        self.assertEqual(printed, [f"plan-fix-restored: {FIRST}"])
        self.assertIn("Done: lead edit", self._done(FIRST))
        self.assertIn(RULE_SENTENCE, prompts[0])

    def test_state_file_is_not_a_task_file(self):
        plan_fix_guard.save_state(self.d)
        self.assertEqual(set(plan_fix_guard._done_texts(self.d)), {FIRST, SECOND})
        self.assertTrue(os.path.exists(os.path.join(self.d, plan_fix_guard.PLAN_DONE_STATE_FILE)))


if __name__ == "__main__":
    unittest.main()
