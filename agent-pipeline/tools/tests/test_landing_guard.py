"""What no longer starts once a stage landed, and which folder says that it did, on a feature made with the real cs-plan commands."""

import argparse
import contextlib
import io
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import cli_plan, phases, phases_test
from pipeline.backlog_landed import landed
from pipeline.configuration import CLEANUP_STEP, EV_LANDED_GUARD, FIX_WEB_STEP
from pipeline.tasks import parse_flags
from pipeline.util import append_event, read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp


def plan(*args):
    with contextlib.redirect_stdout(io.StringIO()):
        return cli_plan.main(list(args))


class Feature(unittest.TestCase):
    """Feature F with the phases 01-a and 02-finish of its Plan.md; the finish phase landed and was cleaned up."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        plan("plan-init", "--feature", "F", "--goal", "g", "--dir", self.d)
        for name in ("a", "finish"):
            plan("phase", "--feature", "F", "--name", name, "--goal", "g", "--done-when", "true", "--paths", f"src/{name}", "--dir", self.d)
        self.first, self.finish = self.folder("01-a"), self.folder("02-finish")
        for phase in ("01-a", "02-finish"):
            self.init(phase)
        self.report(self.first, "task-1")
        self.land(self.finish)

    def folder(self, name):
        return Path(self.d, ".work/F/phases", name)

    def init(self, phase, *args):
        plan("stage-init", "--stage", f"F/phases/{phase}", "--goal", "g", "--dir", self.d, *args)

    def report(self, folder, step):
        folder.mkdir(exist_ok=True)
        append_event(f"{folder}/orch.jsonl", {"ev": "report", "task": step, "verdict": "DONE"})

    def land(self, folder):
        self.report(folder, "local-merge")
        self.report(folder, CLEANUP_STEP)

    def landed(self, phase):
        return landed(Path(self.d), f"F/phases/{phase}")

    def audits(self, phase):
        """-> (the first audit step PHASE gets or "", the events of its guards)."""
        folder = self.folder(phase)
        a = argparse.Namespace(dir=self.d, stage=f"F/phases/{phase}", feature="F")
        evs = read_jsonl(f"{folder}/orch.jsonl")
        flags = {**parse_flags(f"{folder}/TASKS.md"), "test": False, "docs": False, "audit": True}
        with mock.patch.object(phases, "audit_due", return_value=True):
            first = next(phases.audit_phases(a, flags, [], evs), [{"id": ""}])
        return first[0]["id"], [e["what"] for e in read_jsonl(f"{folder}/orch.jsonl") if e["ev"] == EV_LANDED_GUARD]


class WhichPhaseLandedTest(Feature):
    def test_a_finish_phase_that_is_planned_again_has_its_audits(self):
        self.assertEqual(self.audits("02-finish"), ("", ["audits and examiners"]))
        self.assertEqual(self.audits("02-finish"), ("", ["audits and examiners"]))  # said once
        self.init("02-finish", "--archive")
        names = sorted(p.name for p in self.folder("").iterdir())
        self.assertEqual((len(names), names[2].startswith("02-finish-")), (3, True))
        self.assertEqual((self.landed("02-finish"), landed(Path(self.d), "F")), (False, False))
        self.assertEqual(self.audits("02-finish"), ("tools-check", []))

    def test_a_higher_phase_an_earlier_plan_left_does_not_count(self):
        self.init("02-finish", "--archive")
        self.land(self.folder("04-finish"))
        self.assertEqual((self.landed("02-finish"), self.landed("01-a"), landed(Path(self.d), "F")), (False, False, False))

    def test_an_earlier_phase_landed_with_its_feature_until_it_is_planned_again(self):
        self.assertTrue(self.landed("01-a"))
        (self.first / "orch.jsonl").unlink()
        self.assertFalse(self.landed("01-a"))  # planned again, nothing ran yet
        with mock.patch("pipeline.util.now", return_value=time.time() + 60):
            self.report(self.first, "task-1")
        self.assertFalse(self.landed("01-a"))


class FixRoundTest(Feature):
    """Each red check that may open a fix round, in the finish phase that landed."""

    def setUp(self):
        super().setUp()
        self.a = argparse.Namespace(dir=self.d, stage="F/phases/02-finish", feature="F")
        self.evs = []

    def red(self, step):
        self.evs = [{"ev": "report", "task": step, "verdict": "FAIL", "file": ""}]

    def what(self):
        return [e["what"] for e in self.evs if e["ev"] == EV_LANDED_GUARD]

    def ids(self, batches):
        fix = mock.patch.object(phases_test, "check_fix_step", side_effect=lambda *args: {"id": args[2]})
        with fix, mock.patch.object(phases_test, "_no_session_reason", return_value=""):
            return [st["id"] for batch in batches for st in batch]

    def final(self):
        return self.ids(phases_test.test_phases(self.a, {}, {"ui": False}, [{"id": "task-1"}], self.evs))

    def test_a_red_final_test_opens_none(self):
        self.red("final-test")
        self.assertEqual((self.final(), self.what()), (["final-test"], ["fix-plan-test"]))

    def test_a_round_that_ran_before_the_merge_stays(self):
        self.red("final-test")
        self.evs.append({"ev": "report", "task": "fix-plan-test", "verdict": "DONE"})
        self.assertEqual((self.final(), self.what()), (["final-test", "fix-plan-test", "final-test-2"], []))

    def test_red_test_lines_open_none(self):
        self.red("test-lines")
        with mock.patch.object(phases_test, "_lines_run_late", return_value=True):
            got = self.ids(phases_test.test_lines_steps(self.a, {}, self.evs))
        self.assertEqual((got, self.what()), (["test-lines"], ["fix-plan-test-lines"]))

    def test_a_red_browser_check_opens_none(self):
        self.red("final-webtest")
        got = self.ids(phases_test._web_test_phases(self.a, {}, [{"id": "task-1"}], self.evs))
        self.assertEqual((got, self.what()), (["final-webtest", "final-webtest-stop"], [FIX_WEB_STEP]))


if __name__ == "__main__":
    unittest.main()
