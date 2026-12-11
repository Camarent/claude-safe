"""pr-ready poll: a pending check run is settled only by its workflow run of the same name being COMPLETED with SUCCESS. A running or failed run never settles it; an unreadable run list raises CiReadError."""

import json
import os
import sys
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checkruns, pr_checks
from pipeline.configuration import GH_CHECKS_PENDING_RC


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


def runs(*rows):
    """The `gh run list --json name,status,conclusion` answer of ROWS (lower case values, like gh)."""
    return R(0, json.dumps(list(rows)))


def stuck_check(name="build"):
    """A check run that never completed: status in_progress, no conclusion yet."""
    return {"name": name, "app": {"slug": "github-actions"}, "status": "in_progress", "conclusion": None}


def checks(*rows):
    """The check-runs API answer of one page with ROWS."""
    return R(0, json.dumps({"check_runs": list(rows)}))


class StuckPendingCheck(unittest.TestCase):
    def pr_checks(self, table):
        with mock.patch.object(pr_base, "_run", fake({**HEAD, **table})):
            return pr_checks._pr_checks(".", {}, "b")

    def test_stuck_check_with_success_workflow_run_is_settled(self):
        c = self.pr_checks({"gh run list": runs({"name": "build", "status": "completed", "conclusion": "success"}), "gh api": checks(stuck_check())})
        self.assertEqual(c.returncode, 0)

    def test_stuck_check_with_running_workflow_run_stays_pending(self):
        c = self.pr_checks({"gh run list": runs({"name": "build", "status": "in_progress", "conclusion": None}), "gh api": checks(stuck_check())})
        self.assertEqual(c.returncode, GH_CHECKS_PENDING_RC)

    def test_stuck_check_with_failed_workflow_run_is_not_settled(self):
        table = {"gh run list": runs({"name": "build", "status": "completed", "conclusion": "failure"}), "gh api": checks(stuck_check())}
        c = self.pr_checks(table)
        self.assertNotEqual(c.returncode, 0, "a failed run must never let the stuck check pass")
        self.assertEqual(c.returncode, GH_CHECKS_PENDING_RC)

    def test_stuck_check_without_workflow_run_stays_pending(self):
        c = self.pr_checks({"gh run list": runs(), "gh api": checks(stuck_check())})
        self.assertEqual(c.returncode, GH_CHECKS_PENDING_RC)

    def test_settled_check_is_dropped_from_head_runs(self):
        table = {**HEAD, "gh run list": runs({"name": "build", "status": "completed", "conclusion": "success"}), "gh api": checks(stuck_check())}
        with mock.patch.object(pr_base, "_run", fake(table)):
            rows = pr_checks._head_runs(".", {}, "sha")
        self.assertEqual([x["name"] for x in rows], ["build"])
        self.assertEqual(rows[0]["status"], "COMPLETED")

    def test_run_list_error_raises_ci_read_error(self):
        table = {"gh run list": R(1, "", "HTTP 502"), "gh api": checks(stuck_check())}
        with self.assertRaisesRegex(pr_checkruns.CiReadError, "gh run list failed"):
            self.pr_checks(table)

    def test_run_list_without_json_raises_ci_read_error(self):
        table = {"gh run list": R(0, "<html>"), "gh api": checks(stuck_check())}
        with self.assertRaisesRegex(pr_checkruns.CiReadError, "no JSON"):
            self.pr_checks(table)

    def test_settled_by_runs_needs_every_run_of_the_name_to_succeed(self):
        table = {
            "gh run list": runs(
                {"name": "build", "status": "completed", "conclusion": "success"}, {"name": "build", "status": "in_progress", "conclusion": None}
            )
        }
        # `run` is a default argument bound at import: patching pr_base._run would not reach it, and the real gh would run
        self.assertEqual(pr_checkruns.settled_by_runs(".", "sha", run=fake(table)), set())


def head_at(sha):
    """The `gh pr view --json headRefOid` answer: the PR head is SHA."""
    return R(0, json.dumps({"headRefOid": sha}))


class CancelledRuns(unittest.TestCase):
    """A cancelled run is red on the current head; on a head the PR has left it is pending, and the new head decides."""

    def pr_checks(self, head, table, sha=None):
        full = {"gh pr view b --json headRefOid": head_at(head), "gh repo view": R(0, '{"nameWithOwner": "o/r"}'), **table}
        with mock.patch.object(pr_base, "_run", fake(full)):
            return pr_checks._pr_checks(".", {}, "b", sha=sha)

    def test_cancelled_run_of_a_moved_head_is_pending(self):
        table = {"gh run list --commit sha-old": runs({"name": "build", "status": "completed", "conclusion": "cancelled"}), "gh api": checks()}
        c = self.pr_checks("sha-new", table, sha="sha-old")
        self.assertEqual(c.returncode, GH_CHECKS_PENDING_RC)

    def test_new_head_is_read_after_a_moved_head(self):
        table = {
            "gh run list --commit sha-old": runs({"name": "build", "status": "completed", "conclusion": "cancelled"}),
            "gh run list --commit sha-new": runs({"name": "build", "status": "completed", "conclusion": "success"}),
            "gh api": checks(),
        }
        c = self.pr_checks("sha-new", table)
        self.assertEqual(c.returncode, 0)

    def test_lone_cancelled_run_on_current_head_stays_red(self):
        table = {"gh run list --commit sha-old": runs({"name": "build", "status": "completed", "conclusion": "cancelled"}), "gh api": checks()}
        c = self.pr_checks("sha-old", table)
        self.assertEqual(c.returncode, 1)


if __name__ == "__main__":
    unittest.main()
