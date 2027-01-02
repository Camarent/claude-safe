"""Plan review gap history wired into plan_run and plan_check_stage: each review records its gaps, a gap class held by two consecutive reviews gives repeat-gap, and the checklist of the previous review reaches the next planner prompt."""

import argparse
import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_gap_keys, plan_run
from pipeline import session as session_mod
from pipeline.configuration import GAP_CHECKLIST_HEAD, GAP_HISTORY_FILE, PLAN_FILE, PLAN_REVIEW_REPORT_FILE, REPEAT_GAP_PREFIX, WORK_DIR
from pipeline.plan_check_stage import _repeat_gap_problems, check_stage
from pipeline.plan_files import tasks_path
from tests.support.tmpdirs import tracked_mkdtemp

MISSING_GATE = "missing-gate"
UNCOVERED = "uncovered-item"

# ui-gaps-3: three FAILs in a row, each with the same two gaps (owner task for the shared harness file, built shots)
UI_OWNER = "GAP: no task owns tests/harness.ts, the shared harness file; name one owner task for it"
UI_SHOTS = "GAP: the Done line has no gate that checks the built shots"
WRONG_PATH = "GAP: task-4 Predicted paths miss configuration/planning.py"

# later-clear-3 round 1: five gaps in one review
BACKLOG_ROUND_1 = [
    "GAP: no task runs the gates: task-7 is missing the check, ccn and cov run",
    "GAP: task-4 Predicted paths miss configuration/planning.py",
    "GAP: request item 9 has no owner task",
    "GAP: the Goal line disagrees with the task-6 Done line about item 4",
    "GAP: item 7 cites commit c3508950 with no test named",
]

PLAN_TEXT = (
    "# plan\n\n| dir | goal | done when | depends | paths | status | tasks |\n|---|---|---|---|---|---|---|\n| 01-alpha | goal | done | | | pending | 1 |\n"
)


class RepeatGapTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.folder = os.path.join(self.d, WORK_DIR, "f")
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, PLAN_FILE), "w", encoding="utf-8") as f:
            f.write(PLAN_TEXT)
        self.pf = os.path.join(self.d, "p")
        with open(self.pf, "w", encoding="utf-8") as f:
            f.write("goal")
        self.args = argparse.Namespace(dir=self.d, feature="f", prompt_file=self.pf, dry_run=False, model="sonnet", usage="")
        self.printed = []

    def run_plan(self, report_text):
        """One plan run whose plan-reviewer writes report_text on every review; the planner session always says DONE."""

        def reviewer(args, cwd, timeout=None, role=None, env_extra=None):
            with open(os.path.join(self.folder, PLAN_REVIEW_REPORT_FILE), "w", encoding="utf-8") as f:
                f.write(report_text)
            return {"result": "", "error": False}

        with (
            mock.patch.object(session_mod, "session", side_effect=reviewer),
            mock.patch.object(plan_run, "session", return_value="DONE"),
            mock.patch.object(plan_run, "code_context", return_value=""),
            mock.patch.object(plan_run, "check_now", return_value=(1, [])),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch.object(plan_run, "step"),
            mock.patch("builtins.print", side_effect=lambda *x, **k: self.printed.append(" ".join(map(str, x)))),
        ):
            return plan_run.run(self.args)

    def test_ui_gaps_3_second_fail_of_the_same_class_is_a_repeat(self):
        gaps = [UI_OWNER, UI_SHOTS]
        plan_gap_keys.record_gaps(self.folder, gaps)
        self.assertEqual(_repeat_gap_problems(self.folder), [])
        plan_gap_keys.record_gaps(self.folder, gaps)
        problems = _repeat_gap_problems(self.folder)
        self.assertEqual(
            problems,
            [
                f"{REPEAT_GAP_PREFIX} {MISSING_GATE} gap in two consecutive plan reviews of {self.folder}",
                f"{REPEAT_GAP_PREFIX} {UNCOVERED} gap in two consecutive plan reviews of {self.folder}",
            ],
        )

    def test_check_stage_reports_the_repeat_gap(self):
        with open(tasks_path(self.folder), "w", encoding="utf-8") as f:
            f.write("## Tasks\n- [ ] task-1 f - owner: haiku - review: task\n")
        with open(os.path.join(self.folder, "task-1.md"), "w", encoding="utf-8") as f:
            f.write("# task-1\nPredicted paths: src/a.py\n")
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        probs = check_stage(self.folder, repo=self.d)[1]
        self.assertIn(f"{REPEAT_GAP_PREFIX} {UNCOVERED} gap in two consecutive plan reviews of {self.folder}", probs)

    def test_a_new_run_clears_the_history(self):
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        self.run_plan("VERDICT: PASS\n")
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.folder), [])

    def test_first_review_with_five_gaps_gives_no_repeat(self):
        plan_gap_keys.record_gaps(self.folder, BACKLOG_ROUND_1)
        self.assertEqual(_repeat_gap_problems(self.folder), [])

    def test_different_classes_in_two_reviews_do_not_repeat(self):
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        plan_gap_keys.record_gaps(self.folder, [WRONG_PATH])
        self.assertEqual(_repeat_gap_problems(self.folder), [])

    def test_a_clean_review_between_two_fails_breaks_the_repeat(self):
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        plan_gap_keys.record_gaps(self.folder, [])
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER])
        self.assertEqual(_repeat_gap_problems(self.folder), [])

    def test_fail_review_run_records_its_gaps_in_the_history(self):
        self.run_plan(f"{UI_OWNER}\nVERDICT: FAIL\n")
        with open(os.path.join(self.folder, GAP_HISTORY_FILE), encoding="utf-8") as f:
            self.assertIn(UI_OWNER, f.read())

    def test_checklist_of_the_previous_review_reaches_the_next_planner_prompt(self):
        plan_gap_keys.record_gaps(self.folder, [UI_OWNER, UI_SHOTS])
        prompts = []

        def planner(a, c, model, prompt, tag):
            prompts.append(prompt)
            return "DONE"

        with mock.patch.object(plan_run, "session", side_effect=planner):
            plan_run._plan_fix(self.args, SimpleNamespace(sess=[]), "sonnet", "goal", ["problem: x"])
        self.assertEqual(len(prompts), 1)
        self.assertIn(GAP_CHECKLIST_HEAD, prompts[0])
        self.assertIn(UI_OWNER, prompts[0])
        self.assertIn(UI_SHOTS, prompts[0])


if __name__ == "__main__":
    unittest.main()
