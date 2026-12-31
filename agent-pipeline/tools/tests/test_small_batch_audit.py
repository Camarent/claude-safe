"""Small-batch audit: a stage with few counted tasks gets one combined arch audit (sec checklist in its prompt); fix-plan tasks do not count."""

import argparse
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_batch, audit_intake, audit_phases, nits_store
from pipeline.configuration import CLEAN, ESCALATE, FIXES, MODEL_SONNET, WORK_DIR
from pipeline.configuration.status_marks import NITS_MISSING_KEY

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
            mock.patch.object(audit_phases, "pr_alerts_phase", return_value=iter(())),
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

    def write_fix_task(self, tid):
        with open(os.path.join(self.sd, tid + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# {tid}\nAudit-fix: yes\nTest: x\n")

    def test_small_fix_judges_only_the_audit_fix_tasks(self):
        tasks = self.make_tasks(2)
        self.write_fix_task("t0")
        tasks[1]["owner_sonnet"] = True  # a Sonnet owner on a task that is not an audit fix
        self.assertTrue(audit_phases._small_fix(self.a, tasks, FLAGS))
        tasks[0]["owner_sonnet"] = True  # a Sonnet owner on the audit fix
        self.assertFalse(audit_phases._small_fix(self.a, tasks, FLAGS))

    def test_small_fix_judges_all_tasks_when_none_is_an_audit_fix(self):
        tasks = self.make_tasks(2)
        self.assertTrue(audit_phases._small_fix(self.a, tasks, FLAGS))
        tasks[1]["review_sonnet"] = True
        self.assertFalse(audit_phases._small_fix(self.a, tasks, FLAGS))

    def test_small_fix_gives_the_same_answer_on_old_and_new_form_stages(self):
        self.write_fix_task("t0")
        self.write_task("t1")
        old_form = [
            {"id": "t0", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "t1", "wave": 2, "owner_sonnet": True, "review_sonnet": False},
        ]
        new_form = [{k: v for k, v in t.items() if k != "wave"} for t in old_form]
        self.assertEqual(audit_phases._small_fix(self.a, old_form, FLAGS), audit_phases._small_fix(self.a, new_form, FLAGS))
        self.assertTrue(audit_phases._small_fix(self.a, new_form, FLAGS))

    def test_combined_audit_is_not_lowered_to_haiku_after_small_fixes(self):
        tasks = self.make_tasks(3)
        evs = [rep("audit-arch", FIXES)]
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "pr_alerts_phase", return_value=iter(())),
            mock.patch.object(audit_phases, "stale_rerun", return_value=None),
            mock.patch.object(audit_phases, "_fix_phases", return_value=iter(())) as fix,
        ):
            list(audit_phases.audit_rounds(self.a, CFG, FLAGS, tasks, evs))
        self.assertFalse(fix.call_args.args[2].small, "the combined audit's fixes are not small: no Haiku re-check")
        flags = {**FLAGS, audit_batch.COMBINED_FLAG: True}
        again = audit_phases._audit_step(
            self.a, CFG, audit_phases.AuditRun(flags, False, False), audit_phases.AuditStep("audit-arch", "arch-auditor", {CLEAN, FIXES}, "-2", "re-audit")
        )
        self.assertEqual(again["id"], "audit-arch-2")
        self.assertEqual(again["model"], MODEL_SONNET)

    def test_combined_clause_names_the_sec_agent_file_with_env_unset(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(audit_batch.ENV_AGENTS_DIR, None)
            with mock.patch.object(audit_batch, "DEFAULT_AGENTS_DIR", "/agents"):
                clause = audit_batch.combined_clause({audit_batch.COMBINED_FLAG: True}, audit_batch.ARCH_AGENT)
        self.assertIn(os.path.join("/agents", "sec-auditor.md"), clause)
        self.assertIn("Never print secrets or personal data: cite file:line and the kind only.", clause)

    def test_combined_clause_without_any_agents_dir_names_the_file_and_does_not_fail(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(audit_batch.ENV_AGENTS_DIR, None)
            with mock.patch.object(audit_batch, "DEFAULT_AGENTS_DIR", None):
                clause = audit_batch.combined_clause({audit_batch.COMBINED_FLAG: True}, audit_batch.ARCH_AGENT)
        self.assertIn("sec-auditor.md", clause)

    def test_ux_audit_is_unchanged_by_the_combined_audit(self):
        first = audit_phases._first_audits(self.a, CFG, self.d, True, True)
        self.assertEqual(first, [("audit-ux", "ux-reviewer")])

    def write_nits(self):
        """Two open nits items of stage f: a plain one (f-r1#0) and a security one (f-r1#1)."""
        nits_store.write_nits(
            self.d,
            "f",
            "r1",
            [
                {"severity": "nit", "file": "a.py", "line": 3, "text": "rename x"},
                {"severity": "nit", "file": "b.py", "line": 9, "text": "path escapes the root", "area": "security"},
            ],
        )

    def prompt_of(self, steps, step_id):
        return next(s["prompt"] for s in steps if s["id"] == step_id)

    def test_open_nits_items_are_named_in_the_combined_audit_prompt(self):
        self.write_nits()
        arch = self.prompt_of(self.audit_steps(self.make_tasks(4)), "audit-arch")
        self.assertIn("f-r1#0", arch)
        self.assertIn("f-r1#1", arch)
        self.assertIn("path escapes the root", arch)

    def test_security_item_goes_to_audit_sec_when_sec_runs(self):
        self.write_nits()
        steps = self.audit_steps(self.make_tasks(5))
        self.assertIn("f-r1#1", self.prompt_of(steps, "audit-sec"))
        arch = self.prompt_of(steps, "audit-arch")
        self.assertIn("f-r1#0", arch)
        self.assertNotIn("f-r1#1", arch)

    def test_security_item_goes_to_the_combined_audit_in_a_small_stage(self):
        self.write_nits()
        self.assertIn("f-r1#1", self.prompt_of(self.audit_steps(self.make_tasks(4)), "audit-arch"))

    def test_missing_nits_answer_reruns_the_audit_once(self):
        arch = ("audit-arch", "arch-auditor")
        evs = [{"ev": "report", "task": "audit-arch", "verdict": CLEAN, NITS_MISSING_KEY: ["f-r1#0"]}]
        log = os.path.join(self.sd, "orch.jsonl")

        def make_step(k, ag):
            return audit_phases._audit_step(
                self.a, CFG, audit_phases.AuditRun(FLAGS, False, False), audit_phases.AuditStep(k, ag, {CLEAN, FIXES}, "", "re-run")
            )

        first = audit_intake.nits_rerun(log, evs, [arch], make_step)
        again = audit_intake.nits_rerun(log, evs, [arch], make_step)
        self.assertEqual([s["id"] for s in first], ["audit-arch"])
        self.assertEqual(again, [], "the second gap is not re-run: audit_intake blocks it")

    def test_missing_nits_answer_of_the_opus_rerun_reruns_the_opus_step(self):
        arch = ("audit-arch", "arch-auditor")
        evs = [
            {"ev": "report", "task": "audit-arch", "verdict": ESCALATE},
            {"ev": "report", "task": "audit-arch-opus", "verdict": CLEAN, NITS_MISSING_KEY: ["f-r1#0"]},
        ]
        log = os.path.join(self.sd, "orch.jsonl")

        def make_step(k, ag):
            return audit_phases._audit_step(
                self.a, CFG, audit_phases.AuditRun(FLAGS, False, False), audit_phases.AuditStep(k, ag, {CLEAN, FIXES}, "", "re-run", True)
            )

        first = audit_intake.nits_rerun(log, evs, [arch], make_step)
        self.assertEqual([s["id"] for s in first], ["audit-arch-opus"])
        self.assertEqual(evs[-1]["task"], "audit-arch-opus")
        self.assertEqual(audit_intake.nits_rerun(log, evs, [arch], make_step), [])


if __name__ == "__main__":
    unittest.main()
