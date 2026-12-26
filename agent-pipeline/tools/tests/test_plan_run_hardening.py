"""plan_run.run script repairs before a plan-fix session: a Test-line error is autofixed, an oversize stage is converted to phases; each case spends one architect session (fake claude session, temp dir)."""

import argparse
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, plan_run, plan_run_repair
from pipeline import session as session_mod
from pipeline.configuration import PHASES_DIR, PLAN_FILE, PLAN_REVIEW_REPORT_FILE, TASKS_FILE, WORK_DIR
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

ARCHITECT_IDS = ("plan", "plan-opus", "plan-fix")  # the session ids of an architect round (plan_run.session tags)
TEST_LINE_ERROR = "test-line: task-1: runner .venv/bin/python is missing at HEAD"
PHASE_SIZE_ERROR = "phase-size: 22 tasks not yet started in a stage outside phases/"


def task_text(n, wave, depends=()):
    lines = [
        f"# task-{n}: work {n}",
        f"Wave: W{wave}",
        f"Predicted paths: pkg/t{n}.py",
        "Test: scripts/dev.sh test test_work.py",
        f"Done: work {n} is done",
    ]
    if depends:
        lines.append(f"Depends: {', '.join(depends)}")
    return "\n".join(lines) + "\n"


def tasks_md(specs):
    bullets = []
    for n, wave, depends in specs:
        dep = f" - depends: {', '.join(depends)}" if depends else ""
        bullets.append(f"- task-{n} work {n} - review: wave W{wave}{dep}")
    waves = sorted({w for _, w, _ in specs})
    graph = " | ".join(f"wave {w}: " + ", ".join(f"task-{n}" for n, wv, _ in specs if wv == w) for w in waves)
    return "# Tasks\n\n## Tasks\n" + "\n".join(bullets) + f"\n\n## Graph\n{graph}\n"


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
        self.metrics = Ctx(Run(stage="f", dir=self.d)).metrics

    def fake_claude(self, args, cwd, timeout=None, role=None):
        if any(x.startswith("Review the plan") for x in args):
            with open(self.report, "w") as f:
                f.write("VERDICT: DONE\n")
        return {**dict.fromkeys(claude.SUMS, 0), "error": False, "result": "VERDICT: DONE"}

    def run_plan(self, check_now):
        args = argparse.Namespace(dir=self.d, feature="f", prompt_file=self.pf, dry_run=False, model="sonnet", usage="")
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

    def test_oversize_stage_is_converted_with_one_session_and_keeps_every_task(self):
        specs: list[tuple[int, int, list[str]]] = [(n, 1, []) for n in range(1, 13)] + [(n, 2, ["task-12"] if n == 13 else []) for n in range(13, 23)]
        with open(os.path.join(self.folder, TASKS_FILE), "w", encoding="utf-8") as f:
            f.write(tasks_md(specs))
        for n, wave, depends in specs:
            with open(os.path.join(self.folder, f"task-{n}.md"), "w", encoding="utf-8") as f:
                f.write(task_text(n, wave, depends))

        def task_files():
            found = []
            for _root, _dirs, files in os.walk(self.folder):
                found += [f for f in files if f.startswith("task-") and f.endswith(".md")]
            return sorted(found)

        before = task_files()
        self.assertEqual(len(before), 22)

        def check_now(a, goal=""):
            # the stage is over phase_size until it is converted: Plan.md appears, then the plan is valid
            if os.path.exists(os.path.join(self.folder, PLAN_FILE)):
                return (22, [])
            return (22, [PHASE_SIZE_ERROR])

        code = self.run_plan(check_now)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isdir(os.path.join(self.folder, PHASES_DIR)))
        self.assertFalse(os.path.exists(os.path.join(self.folder, TASKS_FILE)))
        self.assertEqual(task_files(), before)
        self.assertEqual(self.architect_sessions(), ["plan"])
        self.assertTrue(self.printed[-1].startswith("OK 22 tasks (plan-fix rounds: 0)"))


if __name__ == "__main__":
    unittest.main()
