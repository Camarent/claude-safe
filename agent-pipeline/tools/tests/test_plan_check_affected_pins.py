"""plan_check_task.check_affected_pins: a test file that pins an Outputs path or a new name, and no Test:/Affected tests: line runs it, is an `affected-pin:` warning."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_task
from pipeline.configuration.pipeline_src import pipeline_src_dir
from pipeline.plan_problem import WARN, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
DECOY = "test_decoy.py"


class AffectedPinsTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        tests = pipeline_src_dir(Path(self.repo)) / "tools" / "tests"
        tests.mkdir(parents=True)
        (tests / DECOY).write_text("# pins src/widget_out.py\nfrom pipeline import widget_out\n", encoding="utf-8")

    def task(self, body):
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check.check_affected_pins(self.d, TID, self.repo)

    def test_decoy_pinning_outputs_path_warns(self):
        probs = self.task("Predicted paths: src/widget_out.py\nOutputs: src/widget_out.py\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("affected-pin:"))
        self.assertIn(DECOY, probs[0])
        self.assertEqual(Problem.parse(probs[0]).level, WARN)

    def test_affected_line_listing_the_decoy_is_silent(self):
        probs = self.task(f"Predicted paths: src/widget_out.py\nOutputs: src/widget_out.py\nAffected tests: {DECOY}\n")
        self.assertEqual(probs, [])

    def test_test_line_running_the_decoy_is_silent(self):
        probs = self.task(f"Predicted paths: src/widget_out.py\nOutputs: src/widget_out.py\nTest: python3 -I ptest.py {DECOY}\n")
        self.assertEqual(probs, [])

    def test_glob_in_test_line_covers_the_decoy(self):
        probs = self.task("Predicted paths: src/widget_out.py\nOutputs: src/widget_out.py\nTest: python3 -I ptest.py 'test_decoy*.py'\n")
        self.assertEqual(probs, [])

    def test_new_name_pinned_by_decoy_warns(self):
        probs = self.task("# T\nPredicted paths: src/x.py\nGoal: add `widget_out` to the output.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("widget_out", probs[0])

    def test_no_outputs_and_no_new_name_is_silent(self):
        self.assertEqual(self.task("Predicted paths: src/widget_out.py\n"), [])

    def test_unrelated_test_file_is_silent(self):
        probs = self.task("Predicted paths: src/other.py\nOutputs: src/other.py\n")
        self.assertEqual(probs, [])

    def test_cli_flag_without_affected_test_warns(self):
        probs = self.task("# T\nPredicted paths: src/x.py\nGoal: add the `--override` flag to the command.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("--override", probs[0])

    def test_cli_flag_with_affected_test_is_silent(self):
        probs = self.task(f"# T\nPredicted paths: src/x.py\nGoal: add the --override flag.\nAffected tests: {DECOY}\n")
        self.assertEqual(probs, [])


class AffectedPinRulesBehaviourTest(unittest.TestCase):
    """Behaviour pins on the moved affected-pin group, through plan_check_task."""

    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        tests = pipeline_src_dir(Path(self.repo)) / "tools" / "tests"
        tests.mkdir(parents=True)
        (tests / DECOY).write_text("# pins src/widget_out.py\nfrom pipeline import widget_out\n", encoding="utf-8")

    def test_check_affected_pins_warns_on_a_pinned_output_nobody_runs(self):
        Path(self.d, TID + ".md").write_text("Predicted paths: src/widget_out.py\nOutputs: src/widget_out.py\n", encoding="utf-8")
        probs = plan_check_task.check_affected_pins(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("affected-pin:"))
        self.assertIn(DECOY, probs[0])

    def test_created_names_takes_backticked_and_path_words(self):
        names = plan_check_task._created_names("Goal: add `widget_out` and new src/gizmo.py\n")
        self.assertEqual(names, {"widget_out", "src/gizmo.py"})

    def test_cli_pin_warning_names_the_flag_without_an_affected_test(self):
        probs = plan_check_task._cli_pin_warning("Goal: add the --override flag.\n", [], TID)
        self.assertEqual(len(probs), 1)
        self.assertIn("--override", probs[0])

    def test_runs_test_matches_path_bare_name_and_glob(self):
        self.assertTrue(plan_check_task._runs_test("tests/test_a.py", ["test_a.py"]))
        self.assertTrue(plan_check_task._runs_test("tests/test_a.py", ["test_*.py"]))
        self.assertFalse(plan_check_task._runs_test("tests/test_a.py", ["other.py"]))


if __name__ == "__main__":
    unittest.main()
