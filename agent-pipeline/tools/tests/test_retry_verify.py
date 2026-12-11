"""orch retry --verify: the task's Test lines and Done gates run on its existing job commit; green records DONE with a report, red records nothing; no dev is started either way."""

import argparse
import contextlib
import io
import json
import os
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, cli_orch_cmds, steps
from pipeline.configuration import MAX_TRIES
from pipeline.steps_dispatch import tries_ask
from tests.support.tmpdirs import tracked_mkdtemp


class RetryVerifyTest(unittest.TestCase):
    def setUp(self):
        self.t = tracked_mkdtemp()
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/.work/s/verify-step.md", "w") as f:
            f.write("Predicted paths: src/x\nTest: scripts/dev.sh test x.py\n")
        self.checks = unittest.mock.patch.object(cli_orch_cmds, "_checks_green", return_value=("Test lines green", 2))
        self.commits = unittest.mock.patch.object(cli_orch_cmds, "_job_has_commits", return_value=True)
        self.refresh = unittest.mock.patch.object(cli_orch_cmds, "_refresh_job", side_effect=AssertionError("verify must not refresh the job"))
        self.mock_checks = self.checks.start()
        self.addCleanup(self.checks.stop)
        self.commits.start()
        self.addCleanup(self.commits.stop)
        self.refresh.start()
        self.addCleanup(self.refresh.stop)

    def verify(self):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step="verify-step", note="", from_step="", addendum="", verify=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli_orch.cmd_reset(a)
        return out.getvalue()

    def log(self):
        path = f"{self.t}/.work/s/orch.jsonl"
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_green_records_done_report_without_dev(self):
        out = self.verify()
        self.assertIn('"recorded": "done"', out)
        self.mock_checks.assert_called_once()
        rep = [e for e in self.log() if e["ev"] == "report"]
        self.assertEqual(len(rep), 1)
        self.assertEqual(rep[0]["verdict"], "DONE")
        self.assertEqual(rep[0]["id"], "retry-1")
        self.assertEqual(rep[0]["task"], "verify-step")
        with open(rep[0]["file"], encoding="utf-8") as f:
            self.assertTrue(f.readline().startswith("VERDICT: DONE"))
        self.assertFalse([e for e in self.log() if e["ev"] in ("dispatch", "retry")])

    def test_mutation_red_test_starts_no_dev(self):
        self.mock_checks.return_value = None
        out = self.verify()
        self.assertIn('"verified": false', out)
        self.assertEqual(self.log(), [])
        self.assertFalse(os.path.exists(f"{self.t}/.work/s/report-retry-1.md"))

    def test_no_job_commit_checks_nothing(self):
        with unittest.mock.patch.object(cli_orch_cmds, "_job_has_commits", return_value=False):
            out = self.verify()
        self.mock_checks.assert_not_called()
        self.assertIn('"verified": false', out)
        self.assertEqual(self.log(), [])

    def test_report_ids_continue(self):
        self.verify()
        self.verify()
        ids = [e["id"] for e in self.log() if e["ev"] == "report"]
        self.assertEqual(ids, ["retry-1", "retry-2"])

    def _log_lines(self, rows):
        with open(f"{self.t}/.work/s/orch.jsonl", "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def _retry_report_text(self):
        rep = [e for e in self.log() if e["ev"] == "report" and e["id"] == "retry-1"]
        with open(rep[0]["file"], encoding="utf-8") as f:
            return f.read()

    def test_green_copies_mutation_line_of_last_dev_report(self):
        rep = f"{self.t}/.work/s/report-dev-1.md"
        with open(rep, "w", encoding="utf-8") as f:
            f.write("VERDICT: DONE\nmutation: skip the rule, its test fails\n")
        self._log_lines([{"ev": "report", "id": "dev-1", "task": "verify-step", "role": "dev", "verdict": "DONE", "file": rep}])
        self.verify()
        self.assertIn("mutation: skip the rule, its test fails\n", self._retry_report_text())

    def test_green_without_dev_report_copies_no_mutation_line(self):
        self.verify()
        self.assertNotIn("mutation:", self._retry_report_text())

    def test_used_up_reviewer_cap_refuses_and_names_retry_from_review(self):
        self._log_lines([{"ev": "dispatch", "id": f"rev-{i}", "task": "verify-step", "role": "reviewer", "model": "sonnet"} for i in range(MAX_TRIES)])
        before = self.log()
        out = self.verify()
        self.assertIn('"verified": false', out)
        self.assertIn("--from review", out)
        self.mock_checks.assert_not_called()
        self.assertEqual(self.log(), before)
        self.assertFalse(os.path.exists(f"{self.t}/.work/s/report-retry-1.md"))

    def test_tries_ask_names_from_review_only_for_reviewer(self):
        a = argparse.Namespace(stage="s", dir=self.t)
        self.assertIn("--from review", tries_ask(a, "verify-step", "reviewer"))
        self.assertNotIn("--from", tries_ask(a, "verify-step", "dev"))

    def test_next_step_asks_for_used_up_reviewer_cap_from_review(self):
        a = argparse.Namespace(stage="s", dir=self.t, orch_events=[])
        task = {"id": "verify-step", "owner_sonnet": False, "review_sonnet": False}
        mine = [
            {"ev": "dispatch", "id": f"rev-{i}", "task": "verify-step", "role": "reviewer", "agent": "reviewer", "model": "sonnet"} for i in range(MAX_TRIES)
        ]
        reviewer_next = {"action": "dispatch", "agent": "reviewer", "role": "reviewer", "model": "sonnet", "why": None}
        with unittest.mock.patch.object(steps, "_next_step", return_value=reviewer_next):
            r = steps.next_step(a, task, mine, "a9")
        assert r is not None  # a used-up cap always asks main; None would fail the lines below
        self.assertEqual(r["action"], "ask_main", r)
        self.assertIn("--from review", r["message"])
