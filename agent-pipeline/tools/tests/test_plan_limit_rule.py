"""The task-limit rule text: a stage outside phases/ names phase_size, a phase names max_tasks, both values quoted; limit messages take their text from it."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_notes
from pipeline.configuration import PHASES_DIR
from pipeline.plan_limit_rule import in_phase_dir, limit_rule_text

CFG = {"max_tasks": 11, "phase_size": 7}


class LimitRuleText(unittest.TestCase):
    def test_stage_outside_phases_names_phase_size_with_both_values(self):
        text = limit_rule_text(CFG, False)
        self.assertIn("phase_size", text)
        self.assertIn("at most 7 tasks", text)
        self.assertIn("11 (max_tasks)", text)

    def test_phase_names_max_tasks_with_both_values(self):
        text = limit_rule_text(CFG, True)
        self.assertIn("max_tasks", text)
        self.assertIn("at most 11 tasks", text)
        self.assertIn("7 (phase_size)", text)

    def test_phase_size_value_in_the_test_cfg_reaches_the_text(self):
        # mutation check: a changed phase_size in CFG must change the stage text
        text = limit_rule_text(dict(CFG, phase_size=9), False)
        self.assertIn("at most 9 tasks", text)
        self.assertNotIn("at most 7 tasks", text)

    def test_in_phase_dir_reads_the_parent_folder(self):
        self.assertTrue(in_phase_dir(os.path.join("x", PHASES_DIR, "p1")))
        self.assertFalse(in_phase_dir(os.path.join("x", ".work", "S")))


class LimitMessages(unittest.TestCase):
    def test_limit_problem_message_quotes_the_configured_numbers(self):
        with mock.patch.object(plan_check_notes, "project", return_value=dict(CFG)), mock.patch.object(plan_check_notes, "_workspace", return_value="ws"):
            msg = plan_check_notes.limit_problem(os.path.join("ws", ".work", "S"), 12)
        self.assertIn("11", msg)
        self.assertIn("7", msg)
        self.assertIn("max_tasks", msg)
        self.assertIn(limit_rule_text(CFG, False), msg)

    def test_limit_problem_within_the_limit_is_empty(self):
        with mock.patch.object(plan_check_notes, "project", return_value=dict(CFG)), mock.patch.object(plan_check_notes, "_workspace", return_value="ws"):
            self.assertEqual(plan_check_notes.limit_problem(os.path.join("ws", ".work", "S"), 11), "")


if __name__ == "__main__":
    unittest.main()
