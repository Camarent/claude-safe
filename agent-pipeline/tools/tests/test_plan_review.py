"""plan_review core: verdict parse, model choice, cover limit, one fix round (fake dispatch and fix, no sessions)."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_review as pr  # import after the sys.path insert above
from pipeline.configuration import (  # import after the sys.path insert above
    PLAN_EXTRA_TASKS_ALLOWED,
    PLAN_REVIEW_MODEL_HEAVY,
    PLAN_REVIEW_MODEL_LIGHT,
    PLAN_REVIEW_SMALL_MAX_TASKS,
    report_input_path,
)

DONE_REPORT = "all fine\nVERDICT: DONE"
FAIL_REPORT = "GAP: phase 2 has no done-when\nGAP: task 3 has no test\nVERDICT: FAIL"


class Recorder:
    """Fake dispatch and fix that record their calls and return canned values."""

    def __init__(self, report="", fix_error=None, dispatch_error=None):
        self.report = report
        self.fix_error = fix_error
        self.dispatch_error = dispatch_error
        self.dispatched = []
        self.fixed = []

    def dispatch(self, model, kind):
        self.dispatched.append((model, kind))
        if self.dispatch_error:
            raise self.dispatch_error
        return self.report

    def fix(self, report_text):
        self.fixed.append(report_text)
        if self.fix_error:
            raise self.fix_error


class ContradictionTest(unittest.TestCase):
    GAP = 'GAP: contradiction: task-2 Done "the flag stays" against 01-a done_when "the flag is gone"'

    def test_a_contradicting_plan_fails_and_goes_to_the_planner_also_when_the_report_says_done(self):
        for verdict in ("FAIL", "DONE"):
            with self.subTest(verdict=verdict):
                rec = Recorder(f"{self.GAP}\nVERDICT: {verdict}")
                result = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
                self.assertEqual((result.verdict, result.gaps), ("FAIL", [self.GAP]))
                self.assertIn(self.GAP, rec.fixed[0])

    def test_another_gap_does_not_change_a_done_report(self):
        rec = Recorder("GAP: task 3 names no test\nVERDICT: DONE")
        self.assertEqual(pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix).verdict, "DONE")

    def test_the_agent_file_carries_the_check(self):
        agent = os.path.join(os.path.dirname(os.path.abspath(pr.__file__)), "..", "..", "agents", "plan-reviewer.md")
        with open(agent, encoding="utf-8") as f:
            self.assertIn("`GAP: contradiction: <task> Done", f.read())


class ParseVerdictTest(unittest.TestCase):
    def test_done_fail_blocked(self):
        self.assertEqual(pr.parse_verdict(DONE_REPORT), "DONE")
        self.assertEqual(pr.parse_verdict(FAIL_REPORT), "FAIL")
        self.assertEqual(pr.parse_verdict("VERDICT: BLOCKED"), "BLOCKED")

    def test_last_verdict_line_wins(self):
        self.assertEqual(pr.parse_verdict("VERDICT: FAIL\nmore\nVERDICT: DONE"), "DONE")

    def test_decoy_verdict_inside_prose_is_ignored(self):
        self.assertEqual(pr.parse_verdict("I will write a VERDICT: DONE line at the end"), "")
        self.assertEqual(pr.parse_verdict("the word VERDICT: FAIL is not a verdict here"), "")

    def test_no_verdict_gives_empty(self):
        self.assertEqual(pr.parse_verdict("no verdict in this report"), "")
        self.assertEqual(pr.parse_verdict(""), "")
        self.assertEqual(pr.parse_verdict(None), "")

    def test_garbled_verdict_gives_empty(self):
        self.assertEqual(pr.parse_verdict("VERDICT: MAYBE"), "")

    def test_gap_lines_and_gap_tasks(self):
        self.assertEqual(pr.parse_gaps(FAIL_REPORT), ["GAP: phase 2 has no done-when", "GAP: task 3 has no test"])
        self.assertEqual(pr.parse_gap_tasks("GAP-TASKS: 4\nGAP: x"), 4)
        self.assertEqual(pr.parse_gap_tasks("GAP: a\nGAP: b\nVERDICT: FAIL"), 2)
        self.assertEqual(pr.parse_gap_tasks("nothing"), 0)


class ReviewModelTest(unittest.TestCase):
    def test_phase_and_task_are_light(self):
        self.assertEqual(pr.review_model(pr.KIND_PHASE), PLAN_REVIEW_MODEL_LIGHT)
        self.assertEqual(pr.review_model(pr.KIND_TASK), PLAN_REVIEW_MODEL_LIGHT)

    def test_cover_is_heavy(self):
        self.assertEqual(pr.review_model(pr.KIND_COVER), PLAN_REVIEW_MODEL_HEAVY)

    def test_single_boundary_by_task_count(self):
        self.assertEqual(pr.review_model(pr.KIND_SINGLE, PLAN_REVIEW_SMALL_MAX_TASKS), PLAN_REVIEW_MODEL_LIGHT)
        self.assertEqual(pr.review_model(pr.KIND_SINGLE, PLAN_REVIEW_SMALL_MAX_TASKS + 1), PLAN_REVIEW_MODEL_HEAVY)

    def test_single_small_is_haiku_and_big_is_sonnet(self):
        self.assertEqual(pr.review_model(pr.KIND_SINGLE, 7), "haiku")
        self.assertEqual(pr.review_model(pr.KIND_SINGLE, 8), "sonnet")

    def test_unknown_kind_raises(self):
        with self.assertRaises(ValueError):
            pr.review_model("nope")


class CoverOverTest(unittest.TestCase):
    def test_equal_is_allowed(self):
        self.assertFalse(pr.cover_over(20, 10, 20, extra=10))

    def test_over_limit_plus_extra_is_over(self):
        self.assertTrue(pr.cover_over(20, 11, 20, extra=10))

    def test_default_extra_comes_from_settings(self):
        limit = 20
        self.assertFalse(pr.cover_over(limit, PLAN_EXTRA_TASKS_ALLOWED, limit))
        self.assertTrue(pr.cover_over(limit, PLAN_EXTRA_TASKS_ALLOWED + 1, limit))


class RunReviewTest(unittest.TestCase):
    def test_done_has_no_fix_call(self):
        rec = Recorder(DONE_REPORT)
        res = pr.run_review(pr.KIND_PHASE, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.rounds, res.gaps), ("DONE", 0, []))
        self.assertEqual(rec.fixed, [])
        self.assertEqual(rec.dispatched, [(PLAN_REVIEW_MODEL_LIGHT, "phase")])

    def test_fail_calls_fix_once_with_report_then_rereviews(self):
        rec = Recorder(FAIL_REPORT)
        res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual(res.verdict, "FAIL")
        self.assertEqual(res.rounds, pr.PLAN_REVIEW_ROUNDS)
        self.assertEqual(rec.fixed, [FAIL_REPORT])
        self.assertEqual(len(rec.dispatched), 1 + pr.PLAN_REVIEW_ROUNDS)
        self.assertEqual(res.gaps, ["GAP: phase 2 has no done-when", "GAP: task 3 has no test"])

    def closing(self, answer):
        """-> (result, gaps given to the close step) of a review whose gaps stay open after the fix round and whose close step gives ANSWER."""
        rec, named = Recorder(FAIL_REPORT), []

        def close(model, gaps):
            named.append((model, gaps))
            if isinstance(answer, Exception):
                raise answer
            return answer

        res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix, close=close)
        self.assertEqual(len(rec.fixed), pr.PLAN_REVIEW_ROUNDS)  # the whole-plan fix does not run again
        return res, named

    def test_gaps_left_after_the_fix_round_get_one_step_for_just_these_gaps(self):
        left = ["GAP: phase 2 has no done-when", "GAP: task 3 has no test"]
        res, named = self.closing(DONE_REPORT)
        self.assertEqual((res.verdict, res.gaps, named), ("DONE", [], [(PLAN_REVIEW_MODEL_LIGHT, left)]))
        res, _ = self.closing(f"VERDICT: FAIL\n{left[1]}")
        self.assertEqual((res.verdict, res.gaps), ("FAIL", left[1:]))

    def test_a_close_step_without_a_clear_answer_closes_nothing(self):
        for answer in ("no verdict", "VERDICT: DONE\nGAP: task 3 has no test", RuntimeError("session died")):
            with self.subTest(answer):
                res, _ = self.closing(answer)
                self.assertEqual(res.verdict, "FAIL")
                self.assertIn("GAP: task 3 has no test", res.gaps)

    def test_the_check_of_the_named_gaps_looks_at_nothing_else(self):
        prompt = pr.build_gap_prompt("f", "/r.md", ["GAP: a", "GAP: b"])
        self.assertIn("Check these gaps only, no other part of the plan.\nGAP: a\nGAP: b\n", prompt)

    def test_fail_with_zero_rounds_has_no_fix_call(self):
        rec = Recorder(FAIL_REPORT)
        with mock.patch.object(pr, "PLAN_REVIEW_ROUNDS", 0):
            res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.rounds), ("FAIL", 0))
        self.assertEqual(rec.fixed, [])
        self.assertEqual(len(res.gaps), 2)

    def test_blocked_verdict_on_cover_has_no_fix(self):
        rec = Recorder("VERDICT: BLOCKED")
        res = pr.run_review(pr.KIND_COVER, rec.dispatch, rec.fix, n_tasks=5, limit=20)
        self.assertEqual(res.verdict, "BLOCKED")
        self.assertEqual(rec.fixed, [])

    def test_size_never_blocks_a_finished_plan(self):
        """A last phase of 41 tasks with no gap was blocked though its reviewer said DONE."""
        rec = Recorder("GAP-TASKS: 0\nVERDICT: DONE")
        with self.assertLogs(pr.logger, "WARNING") as said:
            res = pr.run_review(pr.KIND_COVER, rec.dispatch, rec.fix, n_tasks=41, limit=30)
        self.assertEqual((res.verdict, res.rounds, rec.fixed), ("DONE", 0, []))
        self.assertIn("41 tasks and 0 for the gaps are over the limit of 30; the plan is kept", said.output[0])
        rec = Recorder("GAP-TASKS: 50\nGAP: many\nVERDICT: FAIL")
        res = pr.run_review(pr.KIND_COVER, rec.dispatch, rec.fix, n_tasks=20, limit=20)
        self.assertEqual((res.verdict, res.rounds), ("FAIL", pr.PLAN_REVIEW_ROUNDS))

    def test_cover_within_limit_fails_then_fixes(self):
        rec = Recorder("GAP-TASKS: 2\nGAP: a\nGAP: b\nVERDICT: FAIL")
        res = pr.run_review(pr.KIND_COVER, rec.dispatch, rec.fix, n_tasks=20, limit=20)
        self.assertEqual((res.verdict, res.rounds, res.model), ("FAIL", 1, PLAN_REVIEW_MODEL_HEAVY))
        self.assertEqual(len(rec.fixed), 1)

    def test_garbled_report_gives_empty_verdict_and_no_fix(self):
        rec = Recorder("garbage output, no verdict line")
        res = pr.run_review(pr.KIND_PHASE, rec.dispatch, rec.fix)
        self.assertEqual((res.verdict, res.rounds), ("", 0))
        self.assertEqual(rec.fixed, [])

    def test_dispatch_exception_gives_error_and_no_raise(self):
        rec = Recorder(dispatch_error=RuntimeError("session died"))
        res = pr.run_review(pr.KIND_PHASE, rec.dispatch, rec.fix)
        self.assertEqual(res.verdict, "ERROR")
        self.assertEqual(rec.fixed, [])

    def test_fix_exception_gives_error_and_no_raise(self):
        rec = Recorder(FAIL_REPORT, fix_error=RuntimeError("fix died"))
        res = pr.run_review(pr.KIND_TASK, rec.dispatch, rec.fix)
        self.assertEqual(res.verdict, "ERROR")
        self.assertEqual(len(rec.fixed), 1)

    def test_single_model_follows_task_count(self):
        rec = Recorder(DONE_REPORT)
        pr.run_review(pr.KIND_SINGLE, rec.dispatch, rec.fix, n_tasks=PLAN_REVIEW_SMALL_MAX_TASKS + 1)
        self.assertEqual(rec.dispatched, [(PLAN_REVIEW_MODEL_HEAVY, "single")])


class BuildPromptTest(unittest.TestCase):
    def test_names_request_plan_tasks_and_report(self):
        names = ("request.md", "Plan.md", "TASKS.md")
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, ".work", "feat")
            os.makedirs(folder)
            for name in names:
                with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                    f.write("x\n")
            text = pr.build_prompt(pr.KIND_PHASE, "feat", ".work/feat/review-phase.md", root=root)
            os.remove(os.path.join(folder, "Plan.md"))
            self.assertNotIn("Plan.md,", pr.build_prompt(pr.KIND_TASK, "feat", "r.md", root=root))  # a small job has no Plan.md
        for name in (*names, "review-phase.md"):
            self.assertIn(f".work/feat/{name}", text)
        self.assertIn("`cs-report write --report .work/feat/review-phase.md`", text)
        self.assertIn(report_input_path(".work/feat/review-phase.md"), text)

    def test_the_agent_file_owns_the_report_format(self):
        agent = os.path.join(os.path.dirname(os.path.abspath(pr.__file__)), "..", "..", "agents", "plan-reviewer.md")
        with open(agent, encoding="utf-8") as f:
            text = f.read()
        for part in (
            "for the last-phase cover review only: one line `GAP-TASKS: <n>`",
            "the verdict, in the JSON object of the report command: `DONE`",
            "`GAP: <text>`",
        ):
            self.assertIn(part, text)

    def test_review_prompts_leave_affected_tests_to_the_plan_check(self):
        for kind in (pr.KIND_TASK, pr.KIND_SINGLE, pr.KIND_PHASE):
            text = pr.build_prompt(kind, "feat", "r.md")
            self.assertNotIn("Affected tests:", text)
            self.assertNotIn("affected.py", text)

    def test_unknown_kind_raises(self):
        with self.assertRaises(ValueError):
            pr.build_prompt("nope", "feat", "r.md")


if __name__ == "__main__":
    unittest.main()
