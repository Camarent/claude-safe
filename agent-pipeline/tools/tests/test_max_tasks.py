"""Synthetic tests for the max-tasks-per-stage limit: plan check, runner stop, override, fix tasks exempt."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_check, plan_check_stage
from pipeline.configuration import PLAN_EXTRA_TASKS_ALLOWED
from tests.support.orch_harness import OrchHarness
from tests.support.tmpdirs import tracked_mkdtemp


def table(n):
    return (
        "| task | what | owner | price | review |\n|---|---|---|---|---|\n"
        + "".join(f"| task-{i} | x | dev | 1 | task |\n" for i in range(1, n + 1))
        + "\n## Graph\nGraph: depends\nflags: no-merge no-test no-audit no-retro\n"
    )


class PlanCheckLimit(unittest.TestCase):
    def stage(self, n, cfg=None):
        d = tracked_mkdtemp()
        cfg_file = os.path.join(d, "pipeline.local.json")
        with open(cfg_file, "w") as f:  # no advice while the stage is built; the limit under test is set after that
            f.write('{"max_tasks": 1000}')
        cli_plan.main(["stage-init", "--stage", "S", "--goal", "g", "--dir", d])
        for i in range(1, n + 1):
            self.assertEqual(
                cli_plan.main(
                    ["task", "--stage", "S", "--id", str(i), "--title", f"t{i}", "--paths", f"src/f{i}.py", "--test", "true", "--done", "ok", "--dir", d]
                ),
                0,
            )
        if cfg is not None:
            with open(cfg_file, "w") as f:
                f.write(cfg)
        else:
            os.remove(cfg_file)
        return os.path.join(d, ".work", "S")

    def test_31_tasks_are_advised_against_30_pass_and_the_limit_is_configurable(self):
        def probs(s):
            return [p for p in plan_check_stage.check_stage(s)[1] if "limit" in p]

        self.assertEqual(probs(self.stage(30)), [])
        p = probs(self.stage(31))
        self.assertEqual(len(p), 1)
        self.assertTrue(p[0].startswith("task-limit: 31 tasks"), p)
        self.assertIn("A finished plan is kept", p[0])
        self.assertEqual(plan_check.errors_of(p), [])
        self.assertEqual(probs(self.stage(31, '{"max_tasks": 40}')), [])

    def test_plan_check_counts_what_the_runner_counts(self):
        s = self.stage(1)
        with open(os.path.join(s, "TASKS.md"), "w") as f:
            f.write(table(31))  # table rows are not plan.py bullets, but the runner counts them
        self.assertTrue([p for p in plan_check_stage.check_stage(s)[1] if "limit is 30" in p])

    def test_manual_steps_do_not_count(self):
        s = self.stage(30)
        for _ in range(3):
            cli_plan.main(["manual-step", "--stage", "S", "--text", "ask the owner", "--dir", os.path.dirname(os.path.dirname(s))])
        self.assertEqual([p for p in plan_check_stage.check_stage(s)[1] if "limit" in p], [])

    def test_started_tasks_do_not_count(self):
        s = self.stage(31)
        with open(os.path.join(s, "orch.jsonl"), "w") as f:
            f.write('{"ev": "dispatch", "task": "task-1", "id": "a1"}\n')
        self.assertEqual([p for p in plan_check_stage.check_stage(s)[1] if "limit" in p], [])

    def test_shared_file_across_waves_gives_no_warning(self):
        def run(n):
            d = tracked_mkdtemp()
            cli_plan.main(["stage-init", "--stage", "S", "--goal", "g", "--dir", d])
            for i in range(1, n + 1):
                dep = ["--depends", str(i - 1)] if i > 1 else []
                cli_plan.main(
                    [
                        "task",
                        "--stage",
                        "S",
                        "--id",
                        str(i),
                        "--title",
                        f"t{i}",
                        "--paths",
                        f"web/i18n/en.json,src/f{i}.py",
                        "--test",
                        "true",
                        "--done",
                        "ok",
                        "--dir",
                        d,
                        *dep,
                    ]
                )
            return plan_check_stage.check_stage(os.path.join(d, ".work", "S"))[1]

        # the chain puts each task in its own wave: tasks of different waves never share a wave, so no shared: warning
        self.assertEqual([p for p in run(3) if p.startswith("shared:")], [])
        self.assertEqual([p for p in run(2) if p.startswith("shared:")], [])


class RunnerLimit(OrchHarness):
    def setUp(self):
        super().setUp()
        with open(f"{self.d}/.work/s/TASKS.md", "w") as f:
            f.write(table(31))

    def rows(self, n, more=""):
        with open(f"{self.d}/.work/s/TASKS.md", "w") as f:
            f.write(table(n).replace("\n## Graph", f"{more}\n## Graph"))

    def test_a_plan_inside_the_margin_runs_without_a_question(self):
        self.rows(30 + PLAN_EXTRA_TASKS_ALLOWED)
        self.assertEqual(self.go("next")["action"], "dispatch")

    def test_above_the_margin_the_lead_is_asked_once_and_the_plan_is_kept(self):
        self.rows(31 + PLAN_EXTRA_TASKS_ALLOWED)
        r = self.go("next")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("limit is 30", r["message"])
        self.assertIn("The plan is kept", r["message"])
        self.assertEqual(self.go("next")["action"], "dispatch")

    def asked_then(self, n):
        """-> the action on N tasks after the ask about 41 of them was answered by a new start."""
        self.rows(31 + PLAN_EXTRA_TASKS_ALLOWED)
        self.assertEqual(self.go("next")["action"], "ask_main")
        self.rows(n)
        return self.go("next")

    def test_it_asks_again_only_when_the_plan_grew_by_more_than_the_margin(self):
        self.assertEqual(self.asked_then(31 + 2 * PLAN_EXTRA_TASKS_ALLOWED)["action"], "dispatch")

    def test_a_plan_that_grew_past_the_margin_is_asked_about_again(self):
        again = self.asked_then(32 + 2 * PLAN_EXTRA_TASKS_ALLOWED)
        self.assertEqual(again["action"], "ask_main")
        self.assertIn("has 52 tasks not yet started", again["message"])
        self.assertEqual(self.go("next")["action"], "dispatch")

    def test_a_raised_limit_runs(self):
        self.rows(41)
        self.config(max_tasks=40)
        self.assertEqual(self.go("next")["action"], "dispatch")

    def test_fix_tasks_of_a_fix_round_come_on_top(self):
        with open(f"{self.d}/.work/s/orch.jsonl", "a") as f:
            f.write('{"ev": "report", "id": "a99", "task": "fix-plan-1", "role": "architect", "verdict": "DONE", "reason": "", "file": "x"}\n')
        self.assertEqual(self.go("next")["action"], "dispatch")


if __name__ == "__main__":
    unittest.main()
