"""Fix-plan freshness: the fix plan starts only on audit reports that name the current stage head (a stale one re-runs its audit first), and a fix-plan round that wrote no task skips the plan check."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases, cli_orch, fix_retry, plan_files
from pipeline.audit_format import stage_work_branch
from pipeline.configuration import ARCHITECT, DONE, EV_RETRY, FIX_PLAN
from pipeline.util import paths, read_jsonl

CFG = {"repo": "", "audit_file": "AUDIT.md", "branch_work": "dev", "branch_release": "master"}
FLAGS = {"effort": "medium", "ui": False, "why": ""}
BAD = [("audit-sec", "sec-auditor")]  # the audits that said FIXES (key, agent)


class FixPlanFreshTest(unittest.TestCase):
    def setUp(self):
        from tests.support.gitrepo import git
        from tests.support.tmpdirs import tracked_mkdtemp

        self.git = git
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q")
        self.a = SimpleNamespace(stage="s", dir=self.d, feature=None)
        self.branch = stage_work_branch(self.a, CFG)
        git(self.d, "commit", "-q", "--allow-empty", "-m", "one")
        self.old = git(self.d, "rev-parse", "HEAD")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "two")
        self.cur = git(self.d, "rev-parse", "HEAD")
        git(self.d, "branch", "-f", self.branch, self.cur)  # the stage head now: `two`
        self.w, self.log = paths(self.a)
        os.makedirs(os.path.join(self.w, "audits"), exist_ok=True)
        with open(os.path.join(self.w, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("| id | wave |\n")
        self.evs = []

    def report(self, sha):
        """Write the audit-sec report whose first line names SHA (the head it audited)."""
        with open(os.path.join(self.w, "audits", "audit-sec.md"), "w", encoding="utf-8") as f:
            f.write(f"# sec-auditor, {self.branch} ({sha[:7]})\n\nno findings\n")

    def logged_retries(self):
        return [e for e in read_jsonl(self.log) if e["ev"] == EV_RETRY] if os.path.exists(self.log) else []

    def test_stale_report_reruns_the_audit_before_the_fix_plan(self):
        self.report(self.old)
        rerun = audit_phases.stale_rerun(self.a, CFG, FLAGS, False, False, self.evs, BAD, 1)
        self.assertEqual([s["id"] for s in rerun], ["plan-vs-changes", "audit-sec"])  # the slice rebuilds first
        self.assertEqual([e["task"] for e in self.logged_retries()], ["audit-sec"])

    def test_stale_rerun_is_bounded_to_one_retry_per_audit(self):
        self.report(self.old)
        audit_phases.stale_rerun(self.a, CFG, FLAGS, False, False, self.evs, BAD, 1)
        again = audit_phases.stale_rerun(self.a, CFG, FLAGS, False, False, self.evs, BAD, 1)
        self.assertEqual(again, [])  # the re-run already ran for this round: the fix plan may run on its report
        self.assertEqual(len(self.logged_retries()), 1)

    def test_stale_rerun_rebuilds_the_plan_slice_before_the_audit(self):
        self.report(self.old)
        rerun = audit_phases.stale_rerun(self.a, CFG, FLAGS, False, False, self.evs, BAD, 1)
        ids = [s["id"] for s in rerun]
        self.assertEqual(ids, ["plan-vs-changes", "audit-sec"])  # no audit-context: AUDIT.md has no audit tools here

    def test_current_report_lets_the_fix_plan_run(self):
        self.report(self.cur)
        self.assertEqual(audit_phases.stale_rerun(self.a, CFG, FLAGS, False, False, self.evs, BAD, 1), [])
        self.assertEqual(self.logged_retries(), [])

    def test_fix_plan_already_reported_skips_the_freshness_check(self):
        self.report(self.old)
        self.evs.append({"ev": "report", "task": "fix-plan-1", "verdict": DONE})
        self.assertEqual(audit_phases.stale_rerun(self.a, CFG, FLAGS, False, False, self.evs, BAD, 1), [])
        self.assertEqual(self.logged_retries(), [])

    def test_dispatch_records_the_plan_digest_of_a_fix_plan(self):
        d = {"id": "a1", "task": "fix-plan-1", "role": ARCHITECT, "agent": "architect", "model": "opus", "prompt": "p"}
        cli_orch._record_dispatch(self.a, self.log, [], d)
        rec = [e for e in read_jsonl(self.log) if e["ev"] == "dispatch"][-1]
        self.assertEqual(rec["plan"], plan_files.plan_digest(self.w))

    def _fix_plan_report(self, plan):
        return {"id": "a1", "task": FIX_PLAN + "-1", "role": ARCHITECT, "plan": plan}

    def test_empty_fix_plan_skips_the_plan_check(self):
        # the round wrote no task: TASKS.md still has the digest the dispatch recorded
        d = self._fix_plan_report(plan_files.plan_digest(self.w))
        with mock.patch.object(fix_retry, "start_blocking_problems", return_value=["bad"]) as check:
            fix_retry.plan_check_after_report(self.w, self.log, [], d, DONE)
        check.assert_not_called()
        self.assertEqual(self.logged_retries(), [])

    def test_changed_fix_plan_runs_the_plan_check(self):
        d = self._fix_plan_report("digest-before-the-round")
        with mock.patch.object(fix_retry, "start_blocking_problems", return_value=["bad"]) as check:
            fix_retry.plan_check_after_report(self.w, self.log, [], d, DONE)
        check.assert_called_once()
        self.assertEqual([e["note"] for e in self.logged_retries()], ["bad"])


if __name__ == "__main__":
    unittest.main()
