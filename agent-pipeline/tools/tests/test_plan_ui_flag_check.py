"""plan_check_publish.ui_flag_problems: a task's `UI:` line must agree with its Predicted paths (is_ui_path) and its title (`UI: yes`)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_publish, plan_check_stage, plan_ui
from pipeline.configuration import UI_FLAG_PREFIX
from pipeline.plan_files import read_entries
from tests.support.tmpdirs import tracked_mkdtemp

UI_FILE = "web/app.tsx"
PLAIN_FILE = "agent-pipeline/tools/pipeline/plan_check.py"


class UiFlagCheckTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def stage(self, ui_line, paths, title="build the page", flags=""):
        """A one-task stage: task-1 with the given `UI:` line, Predicted paths and title; FLAGS is the TASKS.md flags line."""
        head = f"flags: {flags}\n\n" if flags else ""
        Path(self.d, "TASKS.md").write_text(
            f"# Stage\n\n{head}## Tasks\n- task-1 {title} - review: task\n\n## Graph\nGraph: depends\n",
            encoding="utf-8",
        )
        lines = [ui_line] if ui_line else []
        Path(self.d, "task-1.md").write_text(
            "\n".join([*lines, f"Predicted paths: {paths}", "Done: the page renders"]) + "\n",
            encoding="utf-8",
        )

    def problems(self):
        return plan_check_publish.ui_flag_problems(self.d, read_entries(self.d))

    def test_ui_no_with_a_ui_predicted_path_is_an_error(self):
        self.stage("UI: no", UI_FILE)
        out = self.problems()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(UI_FLAG_PREFIX))

    def test_ui_yes_needs_the_flag_of_the_stage_or_its_opt_out(self):
        self.stage("UI: yes", UI_FILE)
        (out,) = self.problems()
        self.assertTrue(out.startswith(f"{UI_FLAG_PREFIX} task-1: UI: yes but the stage has no ui flag"))
        self.stage("UI: yes", UI_FILE, flags="no-ui")
        self.assertEqual(self.problems(), [])

    def test_ui_no_with_only_plain_paths_passes_decoy(self):
        self.stage("UI: no", PLAIN_FILE)
        self.assertEqual(self.problems(), [])

    def test_title_with_ui_yes_and_ui_no_in_task_file_is_an_error(self):
        self.stage("UI: no", PLAIN_FILE, title="final check UI: yes")
        out = self.problems()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(UI_FLAG_PREFIX))

    def test_title_with_ui_yes_and_ui_yes_in_task_file_passes(self):
        self.stage("UI: yes", PLAIN_FILE, title="final check UI: yes", flags="ui")
        self.assertEqual(self.problems(), [])

    def test_task_without_a_ui_line_is_not_checked(self):
        self.stage("", UI_FILE)
        self.assertEqual(self.problems(), [])

    def test_title_with_ui_yes_and_no_ui_line_is_not_checked(self):
        self.stage("", PLAIN_FILE, title="final check UI: yes")
        self.assertEqual(self.problems(), [])

    def test_title_says_ui_only_for_a_yes_token(self):
        self.assertTrue(plan_ui.title_says_ui("final check UI: yes"))
        self.assertFalse(plan_ui.title_says_ui("final check UI: no"))
        self.assertFalse(plan_ui.title_says_ui("build the page"))

    def test_title_word_ending_in_ui_is_not_the_ui_token(self):
        self.stage("UI: no", PLAIN_FILE, title="Build GUI: yes")
        self.assertFalse(plan_ui.title_says_ui("Build GUI: yes"))
        self.assertEqual(self.problems(), [])

    def test_ui_flag_on_a_stage_with_no_ui_task_is_one_error_to_drop_the_flag(self):
        self.stage("UI: no", PLAIN_FILE, flags="ui")
        out = self.problems()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(UI_FLAG_PREFIX))
        self.assertIn("drop the ui flag", out[0])

    def test_ui_flag_on_a_stage_with_a_ui_task_passes(self):
        self.stage("UI: yes", UI_FILE, flags="ui")
        self.assertEqual(self.problems(), [])

    def test_ui_flag_on_a_stage_whose_task_declares_ui_yes_passes(self):
        self.stage("UI: yes", PLAIN_FILE, flags="ui")
        self.assertEqual(self.problems(), [])

    def test_ui_flag_on_a_stage_with_a_ui_title_passes(self):
        self.stage("", PLAIN_FILE, title="final check UI: yes", flags="ui")
        self.assertEqual(self.problems(), [])

    def test_no_ui_flag_and_no_ui_task_is_not_an_error(self):
        self.stage("UI: no", PLAIN_FILE)
        self.assertEqual(self.problems(), [])

    def test_check_stage_reports_the_ui_flag_error(self):
        self.stage("UI: no", UI_FILE)
        repo = tracked_mkdtemp()
        _, probs = plan_check_stage.check_stage(self.d, repo)
        self.assertTrue([p for p in probs if p.startswith(UI_FLAG_PREFIX)])


if __name__ == "__main__":
    unittest.main()
