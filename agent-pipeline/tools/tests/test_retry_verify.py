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
        self.refresh = unittest.mock.patch.object(cli_orch_cmds, "refresh_job", side_effect=AssertionError("verify must not refresh the job"))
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


class RetryVerifyWhyTest(unittest.TestCase):
    """retry --verify with _checks_green run for real: testrun.run, testrun.workdir and final_check.run_all are faked."""

    GATES = ("scripts/dev.sh test x", "scripts/dev.sh check")

    def setUp(self):
        import testrun
        from audit import final_check

        self.t = tracked_mkdtemp()
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/.work/s/verify-step.md", "w") as f:
            f.write("Predicted paths: src/x\nTest: scripts/dev.sh test x.py\n")
        with open(f"{self.t}/pipeline.json", "w") as f:
            json.dump({"checks": {"task": [{"name": "unit", "cmd": self.GATES[0]}, {"name": "lint", "cmd": self.GATES[1]}]}}, f)
        self.fake_testrun = self._patch(testrun, "run", return_value=("DONE", "Test lines green"))
        self._patch(testrun, "workdir", return_value=self.t)
        self.gates = self._patch(final_check, "run_all", side_effect=lambda cmds, *a, **k: [(c, 0, 0, "ok") for c in cmds])
        self.commits = self._patch(cli_orch_cmds, "_job_has_commits", return_value=True)
        self._patch(cli_orch_cmds, "refresh_job", side_effect=AssertionError("verify must not refresh the job"))

    def _patch(self, owner, name, **kw):
        p = unittest.mock.patch.object(owner, name, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def verify(self):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step="verify-step", note="", from_step="", addendum="", verify=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli_orch.cmd_reset(a)
        return json.loads(out.getvalue())

    def log(self):
        path = f"{self.t}/.work/s/orch.jsonl"
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def log_path_of(self, why):
        return why.split("output in ", 1)[1].split(";", 1)[0]

    def assert_nothing_recorded(self):
        self.assertEqual(self.log(), [])
        self.assertFalse(os.path.exists(f"{self.t}/.work/s/report-retry-1.md"))

    def test_red_test_line_names_the_command_and_its_log(self):
        self.fake_testrun.return_value = ("FAIL", "`scripts/dev.sh test x.py` exited 1:\nAssertionError: boom")
        out = self.verify()
        self.assertFalse(out["verified"])
        self.assertIn("`scripts/dev.sh test x.py` exited 1", out["why"])
        log_path = self.log_path_of(out["why"])
        self.assertTrue(log_path.startswith(f"{self.t}/.work/s/"), log_path)  # the log lives under the stage folder in .work
        with open(log_path, encoding="utf-8") as f:
            self.assertIn("AssertionError: boom", f.read())
        self.assertFalse(self.gates.called)
        self.assert_nothing_recorded()

    def test_red_gate_names_first_red_gate_and_log_holds_every_red_one(self):
        self.gates.side_effect = lambda cmds, *a, **k: [(cmds[0], 1, 0, "unit out"), (cmds[1], 2, 0, "lint out")]
        out = self.verify()
        self.assertIn(f"`{self.GATES[0]}` exited 1", out["why"])
        self.assertNotIn(self.GATES[1], out["why"])
        with open(self.log_path_of(out["why"]), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("unit out", text)
        self.assertIn("lint out", text)
        self.assert_nothing_recorded()

    def test_red_test_line_quoting_a_skip_note_names_the_command_and_its_log(self):
        from pipeline.configuration import NO_DIFF_NOTE

        self.fake_testrun.return_value = ("FAIL", f"`scripts/dev.sh test test_retry_verify.py` exited 1:\nAssertionError: boom\n{NO_DIFF_NOTE}")
        out = self.verify()
        self.assertFalse(out["verified"])
        self.assertIn("`scripts/dev.sh test test_retry_verify.py` exited 1", out["why"])
        self.assertIn("output in", out["why"])
        with open(self.log_path_of(out["why"]), encoding="utf-8") as f:
            self.assertIn(NO_DIFF_NOTE, f.read())
        self.assertFalse(self.gates.called)
        self.assert_nothing_recorded()

    def test_no_job_commit_says_so_and_names_no_command(self):
        self.commits.return_value = False
        out = self.verify()
        self.assertIn("no job commit", out["why"])
        self.assertNotIn("scripts/dev.sh", out["why"])
        self.fake_testrun.assert_not_called()
        self.assert_nothing_recorded()

    def test_skip_note_says_the_reason_and_names_no_command(self):
        from pipeline.configuration import NO_TEST_NOTE

        self.fake_testrun.return_value = ("DONE", NO_TEST_NOTE)
        out = self.verify()
        self.assertIn(NO_TEST_NOTE.splitlines()[0], out["why"])
        self.assertNotIn("scripts/dev.sh", out["why"])
        self.assert_nothing_recorded()

    def test_skip_note_after_green_lines_is_the_why_not_the_green_line(self):
        from pipeline.configuration import NO_DIFF_NOTE

        self.fake_testrun.return_value = ("DONE", f"1 Test line(s) green in /wt\n{NO_DIFF_NOTE}")
        out = self.verify()
        self.assertIn(NO_DIFF_NOTE, out["why"])
        self.assertNotIn("green", out["why"])
        self.assertNotIn("scripts/dev.sh", out["why"])
        self.assert_nothing_recorded()

    def test_no_job_worktree_says_so_and_names_no_command(self):
        import testrun

        self.fake_testrun.return_value = ("BLOCKED", "no job worktree for this task: the Test lines would run on the main checkout, so they were not run")
        with unittest.mock.patch.object(testrun, "workdir", return_value=None):
            out = self.verify()
        self.assertIn("no job worktree for this task", out["why"])
        self.assertNotIn("scripts/dev.sh", out["why"])
        self.assert_nothing_recorded()
