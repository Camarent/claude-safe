"""audit_phases.ui_e2e_finding: the arch audit fails a `flags: ui` stage whose last wave has no task with an e2e Done line (E2E_DONE_RE)."""

import argparse
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases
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

    def test_e2e_in_earlier_wave_passes_when_last_wave_is_a_fix(self):
        self.write_task("task-1", E2E_DONE)
        self.write_task("task-2", DECOY_DONE)
        self.write_task("task-3", DECOY_DONE)
        tasks = [
            {"id": "task-1", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-2", "wave": 2, "owner_sonnet": False, "review_sonnet": False},
            {"id": "task-3", "wave": 3, "owner_sonnet": False, "review_sonnet": False},
        ]
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, tasks))

    def test_non_ui_stage_untouched(self):
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, PLAIN, self.tasks(DECOY_DONE)))

    def test_no_tasks_no_finding(self):
        self.assertIsNone(audit_phases.ui_e2e_finding(self.a, UI, []))

    def first_steps(self, tasks):
        """The first phase audit_rounds yields, with the audit steps stubbed out."""
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_audit_passes", return_value=iter(())),
        ):
            return list(audit_phases.audit_rounds(self.a, CFG, UI, tasks, []))

    def test_arch_audit_emits_fail_step_and_stops(self):
        phases = self.first_steps(self.tasks(DECOY_DONE))
        self.assertEqual(len(phases), 1)
        step = phases[0][0]
        self.assertEqual(step["id"], "audit-ui-e2e")
        self.assertIn("VERDICT: FAIL", step["prompt"])

    def test_ui_stage_with_e2e_runs_audits(self):
        phases = self.first_steps(self.tasks(E2E_DONE))
        self.assertTrue(all(p[0]["id"] != "audit-ui-e2e" for p in phases))


if __name__ == "__main__":
    unittest.main()
