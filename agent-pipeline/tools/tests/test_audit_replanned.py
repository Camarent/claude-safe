"""A phase of a feature that is planned again after the feature landed has its audits, whatever the logs and folders of the earlier run say."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import cli_orch, cli_plan, phases, pr_mode
from pipeline.configuration import CLEANUP_STEP, LANDING_STEPS
from pipeline.util import append_event, read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

FINISH = "F/phases/02-finish"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


def plan(*args):
    """-> (the exit code of `cs-plan ARGS`, what it printed)."""
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
        return cli_plan.main(list(args)), out.getvalue()


class ReplannedTest(unittest.TestCase):
    """Feature F, made with the real cs-plan commands: the small phase 01-a and its finish phase."""

    def setUp(self):
        for name, value in (("has_origin", False), ("pr_active", False), ("gh_down", False), ("sweep_active", False)):
            patch = mock.patch.object(pr_mode, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.d = tracked_mkdtemp()
        Path(self.d, "pipeline.local.json").write_text('{"worktrees": false, "branch_work": "dev", "qualityrun": false}', encoding="utf-8")
        git(self.d, "init", "-q", "-b", "master")
        Path(self.d, ".git/info/exclude").write_text(".work/\npipeline.local.json\n", encoding="utf-8")
        self.commit("base.txt", "base\n")
        git(self.d, "checkout", "-q", "-b", "dev")
        self.commit("small.txt", "one line\n")
        plan("plan-init", "--feature", "F", "--goal", "g", "--dir", self.d)
        for name in ("a", "finish"):
            plan("phase", "--feature", "F", "--name", name, "--goal", "g", "--done-when", "true", "--paths", f"src/{name}", "--dir", self.d)
            self.init({"a": "01-a", "finish": "02-finish"}[name])
        self.task("1")

    def commit(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")
        git(self.d, "add", name)
        git(self.d, "commit", "-qm", f"change {name}")

    def run_without_audits(self):
        self.assertNotIn("audit-arch", self.drive("F/phases/01-a", due=False))

    def init(self, phase, *args):
        plan("stage-init", "--stage", f"F/phases/{phase}", "--goal", "g", "--dir", self.d, "--flags", "no-docs no-index no-retro no-test", *args)

    def task(self, number):
        """One more task of 01-a."""
        rc, said = plan(
            "task", "--stage", "F/phases/01-a", "--id", number, "--title", "a", "--paths", "src/a", "--test", "true", "--done", "y", "--dir", self.d
        )
        self.assertEqual(rc, 0, said)

    def land(self, folder=FINISH, steps=(*LANDING_STEPS, CLEANUP_STEP)):
        for step in steps:
            append_event(f"{self.d}/.work/{folder}/orch.jsonl", {"ev": "report", "id": step, "task": step, "verdict": "DONE"})

    def orch(self, stage, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli_orch.main([args[0], "--stage", stage, "--dir", self.d, *args[1:]])
        return json.loads(out.getvalue())

    def drive(self, stage, due=True):
        """Runs STAGE by `orch next` to its end or its merge, each step green. DUE: its audits are. -> its steps in order."""
        steps: list[str] = []
        folder = Path(self.d, ".work", stage)
        (folder / "reports").mkdir(exist_ok=True)
        with mock.patch.object(phases, "audit_due", return_value=due):
            for _ in range(40):
                r = self.orch(stage, "next")
                if r["action"] != "dispatch":
                    self.assertTrue(r["action"] == "done" or "--step master-merged" in r["message"], r)
                    return steps
                for d in r["dispatches"]:
                    steps.append(next(e["task"] for e in read_jsonl(f"{folder}/orch.jsonl") if e.get("id") == d["id"]))
                    word = "PASS" if d["agent"] in ("reviewer", "tester") else "CLEAN" if "audit" in d["agent"] else "DONE"
                    (folder / "reports" / f"report-{d['id']}.md").write_text(f"VERDICT: {word}\n", encoding="utf-8")
                    self.orch(stage, "report", "--id", d["id"])
        raise AssertionError(f"no end: {steps}")

    def test_an_audited_middle_phase_planned_again_in_place(self):
        steps = self.drive("F/phases/01-a")
        self.assertEqual([s for s in steps if s.startswith(("audit-arch", "audit-sec"))], ["audit-arch"])
        self.init("01-a", "--archive")
        for n in range(2, 9):
            self.task(str(n))
        self.commit("new.py", "check_permission(user)\nrun(cmd, shell=True)\n" * 1500)
        self.assertIn("audit-sec", self.drive("F/phases/01-a"))

    def test_a_middle_phase_planned_again_in_place(self):
        self.run_without_audits()
        self.land()
        self.init("01-a", "--archive")  # it has no cleanup, so its folder and its log stay
        self.assertTrue(Path(self.d, ".work/F/phases/01-a/orch.jsonl").exists())
        self.task("2")
        steps = self.drive("F/phases/01-a")
        self.assertIn("task-2", steps)
        self.assertIn("audit-arch", steps)

    def test_a_middle_phase_that_goes_on_after_the_landing_starts_nothing(self):
        self.run_without_audits()
        self.land()
        self.assertEqual(self.drive("F/phases/01-a", due=False), [])

    def test_a_finish_phase_planned_again_in_place_after_new_work(self):
        self.run_without_audits()
        self.land(steps=LANDING_STEPS)
        self.init("01-a", "--archive")
        self.task("2")
        self.drive("F/phases/01-a", due=False)
        self.init("02-finish", "--archive")
        self.assertEqual(len(list(Path(self.d, ".work/F/phases").iterdir())), 2)
        self.assertIn("audit-arch", self.drive(FINISH))

    def test_a_finish_phase_beside_its_archived_folder(self):
        self.run_without_audits()
        self.land()
        self.init("02-finish", "--archive")
        self.assertEqual(len(list(Path(self.d, ".work/F/phases").iterdir())), 3)
        self.assertIn("audit-arch", self.drive(FINISH))

    def test_a_higher_phase_an_earlier_plan_left(self):
        self.run_without_audits()
        Path(self.d, ".work/F/phases/04-finish").mkdir()
        self.land("F/phases/04-finish")
        self.assertIn("audit-arch", self.drive(FINISH))


if __name__ == "__main__":
    unittest.main()
