"""When the audits and the examiner looks stay away because the stage landed, and that they run whenever its own log does not prove it."""

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import cli_orch, cli_plan, phases, pr_mode
from pipeline.configuration import CLEANUP_STEP, EV_LANDED_GUARD
from pipeline.landing_guard import after_landing, stage_landed
from pipeline.tasks import parse_flags
from pipeline.util import append_event, read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.tmpdirs import tracked_mkdtemp

FINISH = "F/phases/02-finish"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class LandedTest(unittest.TestCase):
    """What a log proves: {its events: (landed in the direct flow, landed with a pull request)}."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        Path(self.d, ".work/s").mkdir(parents=True)

    def test_only_the_merge_of_the_stage_itself_counts(self):
        local, merged = ({"ev": "report", "task": step, "verdict": "DONE"} for step in ("local-merge", "master-merged"))
        for name, evs, direct, pull in (
            ("nothing", [], False, False),
            ("another step", [{**merged, "task": "push"}], False, False),
            ("local merge", [local], True, False),
            ("local merge, then blocked", [local, {**merged, "verdict": "BLOCKED"}], True, False),
            ("local merge skipped", [{"ev": "skip", "task": "local-merge"}], False, False),
            ("local merge failed at last", [local, {**local, "verdict": "BLOCKED"}], False, False),
            ("merged", [merged], True, True),
            ("merged by hand", [{"ev": "skip", "task": "master-merged"}], True, True),
            ("merged, then retried", [merged, {"ev": "retry", "task": "master-merged"}], False, False),
            ("merged, with a later event that is no report", [merged, {"ev": "dispatch", "task": "master-merged"}], True, True),
            ("no verdict", [{"ev": "report", "task": "master-merged"}], False, False),
        ):
            Path(self.d, ".work/s/orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")
            for flow, want in ((True, direct), (False, pull)):
                with self.subTest(name, direct_flow=flow), mock.patch.object(pr_mode, "direct_flow", return_value=flow):
                    self.assertEqual(stage_landed(argparse.Namespace(dir=self.d, stage="s")), want)

    def test_the_log_names_each_thing_that_did_not_start_once(self):
        log, a = f"{self.d}/.work/s/orch.jsonl", argparse.Namespace(dir=self.d, stage="s")
        append_event(log, {"ev": "report", "task": "master-merged", "verdict": "DONE"})
        evs = read_jsonl(log)
        for what in ("one", "two", "one"):
            self.assertTrue(after_landing(a, evs, what))
        self.assertTrue(after_landing(a, read_jsonl(log), "two"))
        self.assertEqual([e["what"] for e in read_jsonl(log) if e["ev"] == EV_LANDED_GUARD], ["one", "two"])


def plan(*args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return cli_plan.main(list(args))


class FeatureTest(unittest.TestCase):
    """Feature F, made with the real cs-plan commands: phase 01-a ran without audits, 02-finish landed."""

    def setUp(self):
        for name, value in (("has_origin", False), ("pr_active", False), ("gh_down", False), ("sweep_active", False)):
            patch = mock.patch.object(pr_mode, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.d = tracked_mkdtemp()
        Path(self.d, "pipeline.local.json").write_text('{"worktrees": false, "branch_work": "dev", "qualityrun": false}', encoding="utf-8")
        plan("plan-init", "--feature", "F", "--goal", "g", "--dir", self.d)
        for name in ("a", "finish"):
            plan("phase", "--feature", "F", "--name", name, "--goal", "g", "--done-when", "true", "--paths", f"src/{name}", "--dir", self.d)
            self.init({"a": "01-a", "finish": "02-finish"}[name])
        self.task("1")
        self.assertNotIn("audit-arch", self.drive("F/phases/01-a", due=False))
        self.land()

    def init(self, phase, *args):
        plan("stage-init", "--stage", f"F/phases/{phase}", "--goal", "g", "--dir", self.d, "--flags", "no-docs no-index no-retro no-test", *args)

    def task(self, number):
        """One more task of 01-a."""
        rc = plan("task", "--stage", "F/phases/01-a", "--id", number, "--title", "a", "--paths", "src/a", "--test", "true", "--done", "y", "--dir", self.d)
        self.assertEqual(rc, 0)

    def land(self, folder=FINISH):
        for step in ("local-merge", "master-merged", CLEANUP_STEP):
            append_event(f"{self.d}/.work/{folder}/orch.jsonl", {"ev": "report", "task": step, "verdict": "DONE"})

    def orch(self, stage, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli_orch.main([args[0], "--stage", stage, "--dir", self.d, *args[1:]])
        return json.loads(out.getvalue())

    def drive(self, stage, due=True):
        """Runs STAGE by `orch next` to its end, each step green. DUE: its audits are. -> its steps in order."""
        steps: list[str] = []
        folder = Path(self.d, ".work", stage)
        (folder / "reports").mkdir(exist_ok=True)
        with mock.patch.object(phases, "audit_due", return_value=due):
            for _ in range(40):
                r = self.orch(stage, "next")
                if r["action"] != "dispatch":
                    self.assertEqual(r["action"], "done", r)
                    return steps
                for d in r["dispatches"]:
                    steps.append(next(e["task"] for e in read_jsonl(f"{folder}/orch.jsonl") if e.get("id") == d["id"]))
                    word = "PASS" if d["agent"] in ("reviewer", "tester") else "CLEAN" if "audit" in d["agent"] else "DONE"
                    (folder / "reports" / f"report-{d['id']}.md").write_text(f"VERDICT: {word}\n", encoding="utf-8")
                    self.orch(stage, "report", "--id", d["id"])
        raise AssertionError(f"no end: {steps}")

    def finish_audits(self):
        """-> (the first audit step the finish phase gets or "", what the events of the guard name)."""
        folder = Path(self.d, ".work", FINISH)
        a = argparse.Namespace(dir=self.d, stage=FINISH, feature="F")
        flags = {**parse_flags(f"{folder}/TASKS.md"), "test": False, "docs": False, "audit": True}
        first = next(phases.audit_phases(a, flags, [], read_jsonl(f"{folder}/orch.jsonl")), [{"id": ""}])
        return first[0]["id"], [e["what"] for e in read_jsonl(f"{folder}/orch.jsonl") if e["ev"] == EV_LANDED_GUARD]

    def test_a_middle_phase_planned_again_in_place_has_its_audits(self):
        self.init("01-a", "--archive")  # it has no cleanup, so its folder and its log stay
        self.assertTrue(Path(self.d, ".work/F/phases/01-a/orch.jsonl").exists())
        self.task("2")
        steps = self.drive("F/phases/01-a")
        self.assertIn("task-2", steps)
        self.assertIn("audit-arch", steps)

    def test_a_middle_phase_that_goes_on_after_the_landing_starts_nothing(self):
        self.assertEqual(self.drive("F/phases/01-a", due=False), [])

    def test_a_finish_phase_that_is_planned_again_has_its_audits(self):
        for _ in range(2):  # the event is written once
            self.assertEqual(self.finish_audits(), ("", ["audits and examiners"]))
        self.init("02-finish", "--archive")
        self.assertEqual(len(list(Path(self.d, ".work/F/phases").iterdir())), 3)
        self.assertEqual(self.finish_audits(), ("tools-check", []))

    def test_a_higher_phase_an_earlier_plan_left_does_not_count(self):
        self.init("02-finish", "--archive")
        Path(self.d, ".work/F/phases/04-finish").mkdir()
        self.land("F/phases/04-finish")
        self.assertEqual(self.finish_audits(), ("tools-check", []))


if __name__ == "__main__":
    unittest.main()
