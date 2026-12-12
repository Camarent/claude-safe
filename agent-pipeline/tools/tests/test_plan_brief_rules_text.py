"""The planner brief rules text: four blocks (limit, Test-line forms, Done paths, empty checklist); the limit numbers come from the cfg values."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.plan_brief_rules import brief_rules
from pipeline.plan_limit_rule import limit_rule_text

CFG_7 = {"max_tasks": 11, "phase_size": 7}
CFG_11 = {"max_tasks": 7, "phase_size": 11}


class BriefRulesBlocks(unittest.TestCase):
    def test_limit_block_present_with_both_rule_forms(self):
        text = brief_rules(CFG_7)
        self.assertIn(limit_rule_text(CFG_7, False), text)
        self.assertIn(limit_rule_text(CFG_7, True), text)

    def test_test_line_forms_block_present(self):
        text = brief_rules(CFG_7)
        self.assertIn("quoted glob", text)
        self.assertIn("scripts/dev.sh test <file>", text)
        self.assertIn("Never a venv python runner", text)
        self.assertIn("cs-qrun bash -c form", text)
        self.assertIn("never bare `bash -c`", text)

    def test_done_path_block_present(self):
        text = brief_rules(CFG_7)
        self.assertIn("full repo-relative Predicted path, or by a unique basename", text)
        self.assertIn("A Type: report task names its Outputs folder", text)

    def test_empty_checklist_block_present(self):
        self.assertIn("`none:` line with the reason", brief_rules(CFG_7))


class BriefRulesNumbers(unittest.TestCase):
    def test_cfg_values_reach_the_text(self):
        # patch cfg to 7 and 11: each value appears with its setting name
        text_7 = brief_rules(CFG_7)
        self.assertIn("at most 7 tasks not yet started (phase_size)", text_7)
        self.assertIn("at most 11 (max_tasks)", text_7)
        text_11 = brief_rules(CFG_11)
        self.assertIn("at most 11 tasks not yet started (phase_size)", text_11)
        self.assertIn("at most 7 (max_tasks)", text_11)

    def test_phase_size_names_the_stage_rule_and_max_tasks_the_phase_rule(self):
        text = brief_rules(CFG_7)
        stage_rule = limit_rule_text(CFG_7, False)
        phase_rule = limit_rule_text(CFG_7, True)
        self.assertIn("phase_size", stage_rule)
        self.assertNotIn("max_tasks", stage_rule.split(";")[0])
        self.assertIn("max_tasks", phase_rule.split(";")[0])
        self.assertIn(stage_rule, text)
        self.assertIn(phase_rule, text)

    def test_hard_coded_twenty_would_fail(self):
        # mutation check: a hard-coded limit of 20 must not pass for cfg 7
        self.assertNotIn("at most 20", brief_rules(CFG_7))
        self.assertIn("at most 7 tasks", brief_rules(CFG_7))


if __name__ == "__main__":
    unittest.main()
