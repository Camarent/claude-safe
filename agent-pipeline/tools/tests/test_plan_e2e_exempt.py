"""plan_check.ui_e2e_problems: the `no-e2e` flag and a fix-plan round exempt a ui stage from the e2e task rule."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, plan_check, plan_start_gate
from pipeline.configuration import DONE, E2E_PREFIX, EV_REPORT
from pipeline.plan_files import read_entries
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

DECOY_DONE = "Done: the mock and unit tests pass"


class E2eExemptTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "main")

    def stage(self, flags):
        """A one-task ui stage whose only task has a mock-only Done line and a UI path."""
        Path(self.d, "TASKS.md").write_text(
            f"# Stage\n\nflags: {flags}\n\n## Tasks\n- task-1 build the page - review: wave W1\n\n## Graph\nwave 1: task-1\n",
            encoding="utf-8",
        )
        Path(self.d, "task-1.md").write_text(f"Goal: build\nUI: yes\nPredicted paths: web/app.tsx\n{DECOY_DONE}\n", encoding="utf-8")

    def e2e(self, fix_plan=False):
        ents = read_entries(self.d)
        return plan_check.ui_e2e_problems(self.d, ents, fix_plan=fix_plan)

    def test_ui_stage_without_an_e2e_task_is_an_error(self):
        self.stage("ui")
        out = self.e2e()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(E2E_PREFIX))

    def test_ui_stage_with_no_e2e_flag_has_no_e2e_error(self):
        self.stage("ui no-e2e")
        self.assertEqual(self.e2e(), [])

    def test_fix_plan_round_of_a_ui_stage_is_never_blocked(self):
        self.stage("ui")
        self.assertEqual(self.e2e(fix_plan=True), [])

    def test_fix_plan_report_path_does_not_block_a_ui_stage_without_e2e(self):
        """The orchestrator's fix-plan check (plan_check_ask) passes fix_plan itself: a DONE fix-plan report never gets the e2e error."""
        self.stage("ui")
        evs = [{"ev": EV_REPORT, "task": "fix-plan-1", "verdict": DONE}]
        self.assertEqual(cli_orch.plan_check_ask(self.d, evs), "")

    def test_stage_start_path_still_blocks_a_ui_stage_without_e2e(self):
        """The same stage, checked as a stage start (no fix-plan flag), still gets the e2e error from the start gate."""
        self.stage("ui")
        self.assertTrue(any(p.startswith(E2E_PREFIX) for p in plan_start_gate.start_blocking_problems(self.d)))


if __name__ == "__main__":
    unittest.main()
