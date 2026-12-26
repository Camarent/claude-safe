"""Small-batch audit: a stage with few counted tasks gets one combined arch audit (sec checklist in its prompt); fix-plan tasks do not count."""

import argparse
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_batch, audit_phases
from pipeline.configuration import CLEAN, ESCALATE, FIXES, MODEL_SONNET, WORK_DIR

FLAGS = {"effort": None, "why": "", "ui": False}
CFG = {"branch_release": "master", "branch_work": "dev", "docs_dir": "docs", "audit_file": "AUDIT.md", "repo": None}


def rep(task, v):
    return {"ev": "report", "task": task, "verdict": v}


class SmallBatchTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.a = argparse.Namespace(dir=self.d, stage="f", branch=None)
        self.sd = os.path.join(self.d, WORK_DIR, "f")
        os.makedirs(self.sd)

    def write_task(self, tid, fix_plan=False):
        with open(os.path.join(self.sd, tid + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# {tid}\n" + ("Origin: fix-plan\n" if fix_plan else "") + "Test: x\n")

    def make_tasks(self, n, fix_plan=0):
        """n dev tasks plus FIX_PLAN fix-plan tasks; each gets a task file in the stage folder."""
        tasks = []
        for i in range(n + fix_plan):
            tid = f"t{i}"
            self.write_task(tid, fix_plan=i >= n)
            tasks.append({"id": tid, "wave": 1, "owner_sonnet": False, "review_sonnet": False})
        return tasks

    def audit_steps(self, tasks, cfg=CFG, evs=()):
        """Ids and steps of the audits audit_rounds yields with sec on the path (sec_audit_needed mocked True) and the script phases stubbed."""
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "sec_audit_needed", return_value=True),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_pr_alerts_phase", return_value=iter(())),
            mock.patch.object(audit_phases, "_fix_phases", return_value=iter(())),
        ):
            rounds = list(audit_phases.audit_rounds(self.a, cfg, FLAGS, tasks, list(evs)))
        return [s for batch in rounds for s in batch if s["id"].startswith("audit-")]

    def test_threshold_is_a_project_setting_with_default_4(self):
        self.assertEqual(audit_batch.batch_max({}), 4)
        self.assertEqual(audit_batch.batch_max({"small_batch_audit_max_tasks": 2}), 2)
        tasks = self.make_tasks(3)
        self.assertFalse(audit_batch.combined_audit(self.a, {"small_batch_audit_max_tasks": 2}, tasks))
        self.assertTrue(audit_batch.combined_audit(self.a, {}, tasks))

    def test_threshold_zero_turns_the_combined_audit_off(self):
        tasks = self.make_tasks(1)
        self.assertFalse(audit_batch.combined_audit(self.a, {"small_batch_audit_max_tasks": 0}, tasks))
        self.assertEqual([s["id"] for s in self.audit_steps(tasks, {**CFG, "small_batch_audit_max_tasks": 0})], ["audit-sec", "audit-arch"])

    def test_four_tasks_yield_one_combined_arch_audit(self):
        steps = self.audit_steps(self.make_tasks(4))
        self.assertEqual([s["id"] for s in steps], ["audit-arch"])
        arch = steps[0]
        self.assertEqual(arch["model"], MODEL_SONNET)
        self.assertIn(ESCALATE, arch["ok"])
        self.assertIn("sec-auditor.md", arch["prompt"])

    def test_five_tasks_keep_sec_and_arch(self):
        steps = self.audit_steps(self.make_tasks(5))
        self.assertEqual([s["id"] for s in steps], ["audit-sec", "audit-arch"])
        self.assertNotIn("sec-auditor.md", next(s for s in steps if s["id"] == "audit-arch")["prompt"])

    def test_fix_plan_tasks_do_not_count(self):
        tasks = self.make_tasks(4, fix_plan=2)
        self.assertEqual(len(audit_batch.counted_tasks(self.a, tasks)), 4)
        self.assertEqual([s["id"] for s in self.audit_steps(tasks)], ["audit-arch"])

    def test_combined_audit_is_not_lowered_to_haiku_after_small_fixes(self):
        tasks = self.make_tasks(3)
        evs = [rep("audit-arch", FIXES)]
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_pr_alerts_phase", return_value=iter(())),
            mock.patch.object(audit_phases, "stale_rerun", return_value=None),
            mock.patch.object(audit_phases, "_fix_phases", return_value=iter(())) as fix,
        ):
            list(audit_phases.audit_rounds(self.a, CFG, FLAGS, tasks, evs))
        self.assertFalse(fix.call_args.args[6], "the combined audit's fixes are not small: no Haiku re-check")
        flags = {**FLAGS, audit_batch.COMBINED_FLAG: True}
        again = audit_phases._audit_step(self.a, CFG, flags, False, False, "audit-arch", "arch-auditor", {CLEAN, FIXES}, "-2", "re-audit")
        self.assertEqual(again["id"], "audit-arch-2")
        self.assertEqual(again["model"], MODEL_SONNET)

    def test_combined_clause_names_the_sec_agent_file_with_env_unset(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(audit_batch.ENV_AGENTS_DIR, None)
            with mock.patch.object(audit_batch, "DEFAULT_AGENTS_DIR", "/agents"):
                clause = audit_batch.combined_clause({audit_batch.COMBINED_FLAG: True}, audit_batch.ARCH_AGENT)
        self.assertIn(os.path.join("/agents", "sec-auditor.md"), clause)

    def test_combined_clause_without_any_agents_dir_names_the_file_and_does_not_fail(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(audit_batch.ENV_AGENTS_DIR, None)
            with mock.patch.object(audit_batch, "DEFAULT_AGENTS_DIR", None):
                clause = audit_batch.combined_clause({audit_batch.COMBINED_FLAG: True}, audit_batch.ARCH_AGENT)
        self.assertIn("sec-auditor.md", clause)

    def test_ux_audit_is_unchanged_by_the_combined_audit(self):
        first = audit_phases._first_audits(self.a, CFG, self.d, True, True)
        self.assertEqual(first, [("audit-ux", "ux-reviewer")])


if __name__ == "__main__":
    unittest.main()
