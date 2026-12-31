"""Behaviour pins on the cli_plan notices and the ORCHESTRATOR.md re-run bullet: the open-ask and plan-problem notices are printed as before."""

import argparse
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_plan, plan_run
from pipeline.configuration import OPEN_ASK_NOTICE, PLAN_REVIEW_SKIPPED_NOTICE, REUSE_OPT
from tests.support.tmpdirs import tracked_mkdtemp

TASKS_WITH_TASK_ONE = "| task | what | owner | price | review |\n|---|---|---|---|---|\n| task-1 | a | dev | 1 | task |\n\nGraph: depends\n"


class OpenAskNoticeTest(unittest.TestCase):
    """cs-plan task names the driver's open ask on stderr; a stage with no ask prints nothing."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.stage = os.path.join(self.d, ".work", "s")
        os.makedirs(self.stage)
        Path(self.stage, "TASKS.md").write_text(TASKS_WITH_TASK_ONE, encoding="utf-8")
        self.a = argparse.Namespace(stage="s", dir=self.d)

    def _add_task_two(self):
        args = cli_plan._batch_args(self.a, 1, {"id": 2, "title": "t", "paths": "x.py", "test": "python3 -I x", "done": "d"})
        return cli_plan.cmd_task(args)

    def test_open_ask_names_its_step_on_stderr(self):
        Path(self.stage, "BLOCKED.md").write_text("task-1: dev BLOCKED: boom\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self._add_task_two(), 0)
        self.assertEqual(err.getvalue().splitlines(), [OPEN_ASK_NOTICE.format(asks="task-1")])

    def test_stage_without_an_ask_prints_nothing(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self._add_task_two(), 0)
        self.assertEqual(err.getvalue(), "")


class PlanProblemNoticeTest(unittest.TestCase):
    """cs-plan run stops on a plan problem with exit 2 and says the plan review did not run."""

    def test_plan_problem_says_the_review_did_not_run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = plan_run._plan_problems_out(["tasks: task-1 has no Test line"])
        self.assertEqual(rc, 2)
        self.assertIn(PLAN_REVIEW_SKIPPED_NOTICE, out.getvalue().splitlines())

    def test_notice_names_the_reuse_option(self):
        self.assertIn(REUSE_OPT, PLAN_REVIEW_SKIPPED_NOTICE)


def _orchestrator_md() -> Path:
    """-> the ORCHESTRATOR.md of this checkout, found by walking up from this test file."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "agent-pipeline" / "ORCHESTRATOR.md"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("agent-pipeline/ORCHESTRATOR.md not found above this test file")


class ReRunGuidanceTest(unittest.TestCase):
    """The ORCHESTRATOR.md bullet that tells the lead how to re-run a BLOCKED plan names the reuse option."""

    def test_blocked_plan_bullet_names_the_reuse_option(self):
        lines = _orchestrator_md().read_text(encoding="utf-8").splitlines()
        bullets = [ln for ln in lines if ln.startswith("- A plan that ends BLOCKED is never re-sliced")]
        self.assertEqual(len(bullets), 1)
        self.assertIn(REUSE_OPT, bullets[0])


if __name__ == "__main__":
    unittest.main()
