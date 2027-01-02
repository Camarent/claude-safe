"""audit_phases.ui_e2e_finding: the arch audit fails a `flags: ui` stage whose last wave has no task with an e2e Done line (E2E_DONE_RE)."""

import argparse
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan, audit_phases, plan_files
from pipeline.audit_shape import Shape
from pipeline.configuration import CLEANUP_STEP, EV_DISPATCH, EV_REPORT
from tests.support.tmpdirs import tracked_mkdtemp

E2E_DONE = "Done: an end-to-end flow runs in a browser against the running server and passes"
DECOY_DONE = "Done: the mock and unit tests pass"
UI = {"ui": True, "effort": None, "why": ""}
PLAIN = {"ui": False, "effort": None, "why": ""}
CFG = {"audit_file": "AUDIT.md", "branch_release": "master", "branch_work": "dev", "docs_dir": "docs"}


class UiE2eFindingTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.a = argparse.Namespace(dir=self.d, stage="f", branch=None)

    def write_task(self, tid, done):
        os.makedirs(os.path.join(self.d, ".work", "f"), exist_ok=True)
        with open(os.path.join(self.d, ".work", "f", tid + ".md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {tid}\n\n{done}\n")

    def tasks(self, last_done, first_done=DECOY_DONE):
        self.write_task("task-1", first_done)
        self.write_task("task-2", last_done)
        return [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]

    def test_ui_stage_without_e2e_last_task_fails(self):
        finding = audit_phases.ui_e2e_finding(self.a, UI, self.tasks(DECOY_DONE))
        self.assertTrue((finding or "").startswith("FAIL"))

    def test_ui_stage_with_e2e_last_task_passes(self):
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, self.tasks(E2E_DONE)))

    def write_fix(self, tid, done):
        self.write_task(tid, f"Audit-fix: yes\n{done}")

    def test_e2e_in_last_plan_wave_passes_when_a_fix_wave_follows(self):
        self.write_task("task-1", DECOY_DONE)
        self.write_task("task-2", E2E_DONE)
        self.write_fix("task-3", DECOY_DONE)
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-3", "wave": 3, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, tasks))

    def test_fix_header_value_is_case_insensitive(self):
        self.write_task("task-1", E2E_DONE)
        self.write_task("task-2", f"Audit-fix: Yes\n{DECOY_DONE}")
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, tasks))

    def test_e2e_only_in_wave_one_passes_when_last_wave_is_plain(self):
        self.write_task("task-1", E2E_DONE)
        self.write_task("task-2", DECOY_DONE)
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, tasks))

    def test_no_e2e_in_any_wave_fails_without_last_wave_wording(self):
        self.write_task("task-1", DECOY_DONE)
        self.write_task("task-2", DECOY_DONE)
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]
        finding = audit_phases.ui_e2e_finding(self.a, UI, tasks) or ""
        self.assertTrue(finding.startswith("FAIL"))
        self.assertNotIn("last wave", finding)

    def test_fix_task_without_header_and_no_e2e_fails(self):
        self.write_task("task-1", DECOY_DONE)
        self.write_task("task-2", DECOY_DONE)
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 3, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertTrue((audit_phases.ui_e2e_finding(self.a, UI, tasks) or "").startswith("FAIL"))

    def test_e2e_fix_plan_task_without_audit_fix_header_passes(self):
        # an e2e task added after the fix-plan report: Origin: fix-plan, no Audit-fix header, so it counts
        self.write_task("task-1", DECOY_DONE)
        self.write_task("task-2", f"Origin: fix-plan\n{E2E_DONE}")
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, tasks))

    def test_fix_task_with_e2e_and_header_does_not_count(self):
        self.write_task("task-1", DECOY_DONE)
        self.write_fix("task-2", E2E_DONE)
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertTrue((audit_phases.ui_e2e_finding(self.a, UI, tasks) or "").startswith("FAIL"))

    def test_fix_brief_tells_architect_to_mark_fix_tasks(self):
        step = audit_fix_plan.fix_step(self.a, "fix-plan-1", [], "what", "why", [], "")
        self.assertIn("Audit-fix: yes", step["prompt"])

    def test_non_ui_stage_untouched(self):
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, PLAIN, self.tasks(DECOY_DONE)))

    def test_no_tasks_no_finding(self):
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, []))

    def first_steps(self, tasks, evs=()):
        """The first phase audit_rounds yields, with the audit steps stubbed out."""
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "shape_of", return_value=Shape(False, False)),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_audit_passes", return_value=iter(())),
        ):
            return list(audit_phases.audit_rounds(self.a, CFG, UI, tasks, list(evs)))

    def replanned_steps(self, replanned_header):
        """A fix plan, then a replanned task-3 dispatched after it: its Done names the e2e flow, task-1 and task-2 do not."""
        self.write_task("task-1", DECOY_DONE)
        self.write_task("task-2", DECOY_DONE)
        self.write_task("task-3", f"{replanned_header}{E2E_DONE}")
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-3", "wave": 3, "owner_sonnet": False, "review_sonnet": False},
        ]
        evs = [
            {"ev": EV_DISPATCH, "task": "task-2", "role": "dev"},
            {"ev": EV_REPORT, "task": "fix-plan-1", "role": "architect", "verdict": "DONE"},
            {"ev": EV_DISPATCH, "task": "task-3", "role": "dev"},
        ]
        return self.first_steps(tasks, evs)

    def test_replanned_task_without_header_counts_as_e2e(self):
        """The event log's fix ids do not skip a replanned task: only the Audit-fix: yes header excludes a task."""
        phases = self.replanned_steps("")
        self.assertTrue(all(p[0]["id"] != "audit-ui-e2e" for p in phases))

    def test_replanned_task_with_header_does_not_count_as_e2e(self):
        phases = self.replanned_steps("Audit-fix: yes\n")
        self.assertEqual(len(phases), 1)
        self.assertEqual(phases[0][0]["id"], "audit-ui-e2e")

    def test_audit_after_cleanup_does_not_refail_e2e_stage(self):
        """Repro of the false fail: cleanup deletes task-*.md after publish; a later decide re-runs the check on the missing files. The check ran before cleanup, so it stays decided."""
        self.tasks(E2E_DONE)
        for tid in ("task-1", "task-2"):
            os.remove(os.path.join(self.d, ".work", "f", tid + ".md"))
        tasks = [
            {"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
        ]
        evs = [{"ev": EV_REPORT, "task": CLEANUP_STEP, "role": "ops", "verdict": "DONE"}]
        phases = self.first_steps(tasks, evs)
        self.assertTrue(all(p[0]["id"] != "audit-ui-e2e" for p in phases))

    def test_arch_audit_emits_fail_step_and_stops(self):
        phases = self.first_steps(self.tasks(DECOY_DONE))
        self.assertEqual(len(phases), 1)
        step = phases[0][0]
        self.assertEqual(step["id"], "audit-ui-e2e")
        self.assertIn("VERDICT: FAIL", step["prompt"])

    def test_ui_stage_with_e2e_runs_audits(self):
        phases = self.first_steps(self.tasks(E2E_DONE))
        self.assertTrue(all(p[0]["id"] != "audit-ui-e2e" for p in phases))


class UiE2eFeaturePhaseTest(unittest.TestCase):
    """A feature phase: the e2e check counts the tasks of every phase folder, so a finish phase of audit fixes passes when an earlier phase has the flow."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.a = argparse.Namespace(dir=self.d, stage="f/phases/02-finish", branch=None)

    def write_phase(self, folder, tid, done):
        phase_dir = os.path.join(self.d, ".work", "f", "phases", folder)
        os.makedirs(phase_dir, exist_ok=True)
        entry = {"id": tid, "title": tid, "owner": "", "wave": 1, "review": "", "type": "", "depends": []}
        with open(os.path.join(phase_dir, "TASKS.md"), "w", encoding="utf-8") as fh:
            fh.write(plan_files.bullet(entry) + "\n")
        with open(os.path.join(phase_dir, tid + ".md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {tid}\n\n{done}\n")

    def finish_tasks(self):
        return [{"id": "task-2", "wave": 1, "owner_sonnet": False, "review_sonnet": False}]

    def test_finish_phase_of_audit_fixes_passes_when_earlier_phase_has_e2e(self):
        self.write_phase("01-build", "task-1", E2E_DONE)
        self.write_phase("02-finish", "task-2", f"Audit-fix: yes\n{DECOY_DONE}")
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, self.finish_tasks()))

    def test_feature_without_e2e_in_any_phase_still_fails(self):
        self.write_phase("01-build", "task-1", DECOY_DONE)
        self.write_phase("02-finish", "task-2", f"Audit-fix: yes\n{E2E_DONE}")
        finding = audit_phases.ui_e2e_finding(self.a, UI, self.finish_tasks()) or ""
        self.assertTrue(finding.startswith("FAIL"))


if __name__ == "__main__":
    unittest.main()
