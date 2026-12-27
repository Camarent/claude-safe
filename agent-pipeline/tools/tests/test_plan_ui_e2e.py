"""plan_check_publish.ui_e2e_problems: a `flags: ui` stage needs a last-wave task whose Done names an end-to-end flow against a real server or browser (the `e2e:` error)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_publish, plan_check_stage
from pipeline.configuration import E2E_PREFIX
from pipeline.plan_files import read_entries
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

E2E_DONE = "Done: an end-to-end flow runs in a browser against the running server and passes"
DECOY_DONE = "Done: the mock and unit tests pass"


class UiE2eTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "main")

    def stage(self, flags, last_done, first_done=DECOY_DONE, ui_task=True):
        """A two-wave stage: task-1 in W1 (done = FIRST_DONE, a UI task unless UI_TASK is False), task-2 in W2 (done = LAST_DONE)."""
        Path(self.d, "TASKS.md").write_text(
            f"# Stage\n\nflags: {flags}\n\n## Tasks\n"
            "- task-1 build the page - review: wave W1\n"
            "- task-2 final check - review: wave W2\n\n"
            "## Graph\nwave 1: task-1 | wave 2: task-2\n",
            encoding="utf-8",
        )
        ui_lines = "UI: yes\nPredicted paths: web/app.tsx\n" if ui_task else ""
        Path(self.d, "task-1.md").write_text(f"Goal: build\n{ui_lines}{first_done}\n", encoding="utf-8")
        Path(self.d, "task-2.md").write_text(f"Goal: check\n{last_done}\n", encoding="utf-8")

    def e2e(self):
        ents = read_entries(self.d)
        return plan_check_publish.ui_e2e_problems(self.d, ents)

    def test_ui_stage_whose_last_wave_names_an_e2e_flow_passes(self):
        self.stage("ui", E2E_DONE)
        self.assertEqual(self.e2e(), [])

    def test_ui_stage_with_only_a_mock_unit_decoy_in_last_wave_is_an_error(self):
        self.stage("ui", DECOY_DONE)
        out = self.e2e()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(E2E_PREFIX))

    def test_e2e_without_a_real_server_or_browser_is_an_error(self):
        self.stage("ui", "Done: an e2e test passes in CI")
        out = self.e2e()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(E2E_PREFIX))

    def test_e2e_done_only_in_an_audit_fix_task_is_an_error(self):
        self.stage("ui", f"Audit-fix: yes\n{E2E_DONE}")
        out = self.e2e()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(E2E_PREFIX))

    def test_e2e_done_in_an_earlier_wave_satisfies_the_stage(self):
        self.stage("ui", DECOY_DONE, first_done=E2E_DONE)
        self.assertEqual(self.e2e(), [])

    def test_no_e2e_in_any_wave_is_an_error(self):
        self.stage("ui", DECOY_DONE, first_done=DECOY_DONE)
        out = self.e2e()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(E2E_PREFIX))
        self.assertNotIn("last wave", out[0])

    def test_ui_stage_with_no_ui_task_is_left_to_the_ui_flag_error(self):
        self.stage("ui", DECOY_DONE, ui_task=False)
        self.assertEqual(self.e2e(), [])

    def test_non_ui_stage_is_untouched_even_with_the_decoy(self):
        self.stage("docs", DECOY_DONE)
        self.assertEqual(self.e2e(), [])

    def test_check_stage_reaches_the_e2e_check(self):
        self.stage("ui", DECOY_DONE)
        _, probs = plan_check_stage.check_stage(self.d, self.repo)
        self.assertTrue([p for p in probs if p.startswith(E2E_PREFIX)])


if __name__ == "__main__":
    unittest.main()
