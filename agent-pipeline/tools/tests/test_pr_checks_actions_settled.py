"""pr-ready settles a pending Actions check run by its workflow runs: a check run named after a job (not the workflow) stays pending until every workflow run of the head is COMPLETED with SUCCESS. Decoys: another app, a running or failed run, no run at all."""

import json
import os
import sys
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checks
from pipeline.configuration import GH_CHECKS_PENDING_RC

RED_RC = 1


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


def fake(table):
    """Runner: the first table key that is a prefix of the space-joined command wins; default R(0)."""

    def run(args, cwd=None, timeout=120):
        line = " ".join(args)
        for k, v in table.items():
            if line.startswith(k):
                return v
        return R(0)

    return run


HEAD = {
    "gh pr view b --json headRefOid": R(0, '{"headRefOid": "sha"}'),
    "gh repo view": R(0, '{"nameWithOwner": "o/r"}'),
}


def workflow(name, status="completed", conclusion: str | None = "success"):
    """One `gh run list` row of a workflow run."""
    return {"name": name, "status": status, "conclusion": conclusion}


def runs(*rows):
    return R(0, json.dumps(list(rows)))


def job_check(name="build job", app="github-actions", status="in_progress", conclusion=None):
    """A check run named after a job of the workflow (not the workflow name), as the check-runs API gives it."""
    return {"name": name, "app": {"slug": app}, "status": status, "conclusion": conclusion}


def checks(*rows):
    return R(0, json.dumps({"check_runs": list(rows)}))


class ActionsCheckSettledByWorkflowRuns(unittest.TestCase):
    def pr_checks(self, table):
        with mock.patch.object(pr_base, "_run", fake({**HEAD, **table})):
            return pr_checks._pr_checks(".", {}, "b")

    def test_job_named_check_is_settled_when_every_workflow_run_succeeded(self):
        c = self.pr_checks({"gh run list": runs(workflow("CI")), "gh api": checks(job_check())})
        self.assertEqual(c.returncode, 0)

    def test_job_named_check_stays_pending_while_a_workflow_run_is_running(self):
        table = {"gh run list": runs(workflow("CI"), workflow("Lint", status="in_progress", conclusion=None)), "gh api": checks(job_check())}
        self.assertEqual(self.pr_checks(table).returncode, GH_CHECKS_PENDING_RC)

    def test_job_named_check_is_not_settled_when_a_workflow_run_failed(self):
        table = {"gh run list": runs(workflow("CI"), workflow("Lint", conclusion="failure")), "gh api": checks(job_check())}
        self.assertEqual(self.pr_checks(table).returncode, GH_CHECKS_PENDING_RC)

    def test_failed_workflow_run_is_red_once_the_job_check_completed(self):
        table = {
            "gh run list": runs(workflow("CI"), workflow("Lint", conclusion="failure")),
            "gh api": checks(job_check(status="COMPLETED", conclusion="SUCCESS")),
        }
        self.assertEqual(self.pr_checks(table).returncode, RED_RC)

    def test_job_named_check_stays_pending_with_no_workflow_run(self):
        c = self.pr_checks({"gh run list": runs(), "gh api": checks(job_check())})
        self.assertEqual(c.returncode, GH_CHECKS_PENDING_RC)

    def test_pending_check_of_another_app_stays_pending(self):
        table = {"gh run list": runs(workflow("CI")), "gh api": checks(job_check(app="some-other-app"))}
        self.assertEqual(self.pr_checks(table).returncode, GH_CHECKS_PENDING_RC)


if __name__ == "__main__":
    unittest.main()
