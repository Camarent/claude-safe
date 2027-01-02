"""The scope-list step: after the report preflight and before the pre-review and the reviewer, once per dev DONE, never sending the task back.
The reviewer brief names the task's scope report file in the stage's reports folder."""

import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps
from pipeline.configuration import DONE, EV_DISPATCH, EV_REPORT, REPORTS_DIR, SCOPE_REPORT_NAME, SCOPE_WHY, WORK_DIR
from pipeline.report_preflight import PREFLIGHT_WHY

TID = "task-1"


class ScopeStepOrder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = os.path.realpath(tmp.name)
        os.makedirs(os.path.join(self.d, WORK_DIR, "s"))
        self.a = types.SimpleNamespace(dir=self.d, stage="s", orch_events=[])
        self.rep = os.path.join(self.d, "dev-report.md")
        with open(self.rep, "w", encoding="utf-8") as f:
            f.write("VERDICT: DONE\n")
        self.patch(
            {
                "pipeline.steps.testrun_on": False,
                "pipeline.steps_review.qualityrun_on": False,
                "pipeline.steps_review.task_gates_on": False,
                "pipeline.steps_review.no_commit_ask": None,
                "pipeline.steps_review.changed_tests": [],
            }
        )

    def patch(self, values):
        for target, value in values.items():
            p = mock.patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def write_brief(self, done=True):
        lines = ["Goal: demo", "Predicted paths: a.txt"] + (["Done: C1: demo"] if done else [])
        with open(os.path.join(self.d, WORK_DIR, "s", f"{TID}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def step(self, mine):
        return steps.next_step(self.a, {"id": TID}, mine, "rid")

    def run_script(self, mine, why_prefix, verdict=DONE):
        """Log the script dispatch the driver would log for the last step, then its report; -> the events list."""
        r = self.step(mine)
        self.assertEqual(r["agent"], "script")
        self.assertTrue(r["why"].startswith(why_prefix), r["why"])
        mine.append({"ev": EV_DISPATCH, "id": r["id"], "role": "script", "why": r["why"], "task": TID, "model": None})
        mine.append({"ev": EV_REPORT, "id": r["id"], "role": "script", "verdict": verdict, "file": self.rep, "task": TID})
        return mine

    def dev_done(self):
        return [
            {"ev": EV_DISPATCH, "id": "d1", "role": "dev", "why": "", "task": TID, "model": "haiku"},
            {"ev": EV_REPORT, "id": "d1", "role": "dev", "verdict": DONE, "file": self.rep, "task": TID},
        ]

    def test_order_is_preflight_then_scope_then_reviewer(self):
        self.write_brief()
        mine = self.run_script(self.dev_done(), PREFLIGHT_WHY)
        r = self.step(mine)
        self.assertEqual(r["why"], SCOPE_WHY)
        self.assertIn("scope_list.py", r["prompt"])
        mine = self.run_script(mine, SCOPE_WHY)
        r = self.step(mine)
        self.assertEqual(r["agent"], "reviewer")

    def test_scope_runs_once_per_dev_done(self):
        self.write_brief()
        mine = self.run_script(self.dev_done(), PREFLIGHT_WHY)
        mine = self.run_script(mine, SCOPE_WHY)
        self.assertNotEqual(self.step(mine).get("why"), SCOPE_WHY)

    def test_task_without_done_line_still_scopes(self):
        self.write_brief(done=False)
        r = self.step(self.dev_done())
        self.assertEqual(r["why"], SCOPE_WHY)

    def test_reviewer_brief_names_the_scope_report(self):
        self.write_brief()
        mine = self.run_script(self.dev_done(), PREFLIGHT_WHY)
        mine = self.run_script(mine, SCOPE_WHY)
        path = os.path.join(self.d, WORK_DIR, "s", REPORTS_DIR, SCOPE_REPORT_NAME.format(task=TID))
        self.assertNotIn(path, self.step(mine)["prompt"])  # a file that is not there is not named
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("# scope\n")
        self.assertIn(path, self.step(mine)["prompt"])


if __name__ == "__main__":
    unittest.main()
