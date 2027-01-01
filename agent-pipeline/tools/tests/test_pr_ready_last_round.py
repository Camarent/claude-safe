"""The last pr-ready round must be DONE: a FAIL there, with or without a verdict line, stops the stage at pr-ready with the red check
named, and nothing is merged."""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch
from pipeline.cli_wave_ask import ask_text
from tests.support import pr_steps

RED_CI = "CI red on stage/s at sha: unit-tests"
LOG = "\n".join(f"| log line {n}" for n in range(20))


class LastRound(pr_steps.Base):
    def setUp(self):
        super().setUp()
        self.stage = Path(self.d, ".work", "s")
        (self.stage / "reports").mkdir(parents=True)
        (self.stage / "TASKS.md").write_text(pr_steps.TASKS, encoding="utf-8")
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"qualityrun": False, "testrun": False, "findings_fix_rounds": 0}), encoding="utf-8")
        pr_steps.git(self.d, "add", "-A")
        pr_steps.git(self.d, "commit", "-q", "-m", "files")
        self.add_origin()

    def go(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            cli_orch.main([args[0], "--stage", "s", "--dir", self.d, *args[1:]])
        return json.loads(out.getvalue())

    def dispatched_ids(self):
        """-> {dispatch id: step id} of the stage log."""
        events = map(json.loads, (self.stage / "orch.jsonl").read_text(encoding="utf-8").splitlines())
        return {e["id"]: e["task"] for e in events if e["ev"] == "dispatch"}

    def run_until_stop(self, ready_report):
        """Every step passes but pr-ready, whose report is READY_REPORT -> the decision that is not a dispatch."""
        for _ in range(30):
            r = self.go("next")
            if r["action"] != "dispatch":
                return r
            for d in r["dispatches"]:
                text = ready_report if self.dispatched_ids()[d["id"]] == "pr-ready" else f"VERDICT: {'PASS' if d['agent'] == 'reviewer' else 'DONE'}\n"
                (self.stage / "reports" / f"report-{d['id']}.md").write_text(text, encoding="utf-8")
                self.go("report", "--id", d["id"])
        raise AssertionError("no end")

    def test_a_red_last_round_blocks_at_pr_ready_and_names_the_check(self):
        for first in ("", "VERDICT: FAIL\n", "VERDICT: BLOCKED\n"):
            with self.subTest(first):
                (self.stage / "orch.jsonl").unlink(missing_ok=True)
                r = self.run_until_stop(f"{first}{RED_CI}\n{LOG}\n")
                self.assertNotIn("master-merged", self.dispatched_ids().values())
                self.assertEqual(r["action"], "ask_main")
                self.assertTrue(r["message"].startswith("pr-ready: "), r["message"])
                self.assertIn(RED_CI, ask_text(SimpleNamespace(stage=str(self.stage), dir=self.d), r["message"]))


if __name__ == "__main__":
    unittest.main()
