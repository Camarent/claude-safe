"""plan_run.run script repairs before a plan-fix session: a Test-line error is autofixed, a plan over a shape limit is kept; each case spends one architect session (fake claude session, temp dir)."""

import argparse
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, plan_run, plan_run_repair
from pipeline import session as session_mod
from pipeline.configuration import PHASES_DIR, PLAN_REVIEW_REPORT_FILE, WORK_DIR
from pipeline.configuration.plan_tool import PLAN_OVER_EVENT
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

ARCHITECT_IDS = ("plan", "plan-opus", "plan-fix")  # the session ids of an architect round (plan_run.session tags)
TEST_LINE_ERROR = "test-line: task-1: runner .venv/bin/python is missing at HEAD"
PHASE_SIZE = "phase-size: 22 tasks not yet started in a stage outside phases/"


class PlanRunHardeningTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.pf = os.path.join(self.d, "p")
        with open(self.pf, "w") as f:
            f.write("goal")
        self.folder = os.path.join(self.d, WORK_DIR, "f")
        os.makedirs(self.folder)
        self.report = os.path.join(self.folder, PLAN_REVIEW_REPORT_FILE)
        self.printed = []
        self.started = []
        self.metrics = Ctx(Run(stage="f", dir=self.d)).metrics

    def fake_claude(self, args, cwd, timeout=None, role=None, env_extra=None):
        self.started.append(args)
        if any(x.startswith("Review the plan") for x in args):
            with open(self.report, "w") as f:
                f.write("VERDICT: DONE\n")
        return {**dict.fromkeys(claude.SUMS, 0), "error": False, "result": "VERDICT: DONE"}

    def run_plan(self, check_now, model="sonnet"):
        args = argparse.Namespace(dir=self.d, feature="f", prompt_file=self.pf, dry_run=False, model=model, usage="")
        with (
            mock.patch.object(session_mod, "session", side_effect=self.fake_claude),
            mock.patch.object(plan_run, "code_context", return_value=""),
            mock.patch.object(plan_run, "repo_of", return_value=self.d),
            mock.patch.object(plan_run, "check_now", side_effect=check_now),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch("builtins.print", side_effect=lambda *x, **k: self.printed.append(" ".join(map(str, x)))),
        ):
            return plan_run.run(args)

    def architect_sessions(self):
        return [e["id"] for e in read_jsonl(self.metrics) if e.get("ev") == "session" and e.get("id") in ARCHITECT_IDS]

    def test_test_line_autofix_clears_the_error_with_one_session(self):
        state = {"fixed": False}

        def autofix(d, repo, edit):
            state["fixed"] = True  # the script rewrote the Test line
            return ["task-1"]

        def check_now(a, goal=""):
            return (3, [] if state["fixed"] else [TEST_LINE_ERROR])

        with mock.patch.object(plan_run_repair, "autofix_stage", side_effect=autofix) as fix:
            code = self.run_plan(check_now)
        self.assertEqual(code, 0)
        self.assertEqual(fix.call_count, 1)
        self.assertEqual(self.architect_sessions(), ["plan"])
        self.assertEqual(self.printed[-1], "OK 3 tasks (plan-fix rounds: 0)")

    def test_a_plan_over_a_shape_limit_is_kept_and_recorded(self):
        code = self.run_plan(lambda a, goal="": (22, [PHASE_SIZE, "size: task-1: big"]))
        self.assertEqual(code, 0)
        self.assertEqual(self.architect_sessions(), ["plan"])
        self.assertFalse(os.path.isdir(os.path.join(self.folder, PHASES_DIR)))
        self.assertEqual(self.printed[-1], f"{PHASE_SIZE}\nsize: task-1: big\nOK 22 tasks (plan-fix rounds: 0)")
        over = [e["findings"] for e in read_jsonl(self.metrics) if e["ev"] == PLAN_OVER_EVENT]
        self.assertEqual(over, [[PHASE_SIZE]])

    def test_a_plan_fix_after_opus_is_sent_to_the_decisions_of_that_plan(self):
        for name in ("Plan.md", "TASKS.md", "plan-last.md"):  # the report goes before the next session starts, so it is not named
            with open(os.path.join(self.folder, name), "w") as f:
                f.write("x\n")
        for model in ("opus", "sonnet"):
            with self.subTest(model):
                self.started.clear()
                answers = [(3, ["duplicate: task-1: x"]), (3, [])]
                with mock.patch.object(plan_run, "script_repair", return_value=False), mock.patch.object(plan_run, "review_plan", return_value=(3, [], [])):
                    self.assertEqual(self.run_plan(lambda a, goal="", answers=answers: answers.pop(0), model), 0)
                plan, fix = (" ".join(args) for args in self.started)
                self.assertIn("--model sonnet", fix)
                note = "Opus wrote this plan. Its decisions stand in .work/f/: Plan.md, TASKS.md, and in the task files."
                self.assertEqual((note in fix, note in plan), (model == "opus", False), fix[-3000:])

    def test_the_plan_reviewer_has_its_metrics_row(self):
        self.run_plan(lambda a, goal="": (3, []))
        rows = [(e["id"], e["agent"], e["verdict"]) for e in read_jsonl(self.metrics) if e["ev"] == "session"]
        self.assertEqual(rows, [("plan", "architect", "DONE"), ("plan-review", "plan-reviewer", "DONE")])


if __name__ == "__main__":
    unittest.main()
