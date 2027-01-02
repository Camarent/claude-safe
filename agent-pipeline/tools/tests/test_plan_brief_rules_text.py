"""The planner brief rules text: four blocks (limit, Test-line forms, path rule, empty checklist); the limit numbers come from the cfg values. The task command and checklist of build_prompt too."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_allowed, plan_files, plan_run, plan_syntax
from pipeline.configuration import MODEL_SONNET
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
        self.assertIn("Quote a glob", text)
        self.assertIn("several commands are several Test lines", text)
        accepted, refused = text.split("Refused here: ")
        self.assertIn("`pytest tests/test_x.py`", accepted)
        self.assertIn("`bash -c 'setup && pytest tests/test_x.py'`", refused)

    def test_each_form_is_shown_as_the_check_judges_it(self):
        cfg = {**CFG_7, "affected_test_cmd": {"spec/*": "pytest {files}", "odd/*": "bash -c true"}}
        accepted, refused = plan_allowed.test_forms(cfg)
        self.assertEqual(accepted[0], "pytest spec/*")
        self.assertNotIn("bash -c true", accepted)
        with tempfile.TemporaryDirectory() as d:
            for cmd, wanted in [*((x, []) for x in accepted), *((x, [x]) for x in refused)]:
                Path(d, "task-1.md").write_text(f"# task-1: x\nTest: {plan_files.with_qrun(cmd)}\nDone: ok\nturns <= 9\n", encoding="utf-8")
                self.assertEqual(bool(plan_allowed.check_session_commands(d, "task-1", d)), bool(wanted), cmd)

    def test_path_block_present(self):
        text = brief_rules(CFG_7)
        self.assertIn("Tracked paths stay relative", text)
        self.assertIn("A Type: report task names its Outputs folder", text)

    def test_done_path_naming_rule_is_gone(self):
        self.assertNotIn("unique basename", brief_rules(CFG_7))


class BuildPromptTaskCommand(unittest.TestCase):
    def setUp(self):
        self.a = SimpleNamespace(feature="f", dir=".", usage=plan_syntax.usage_text(cli_plan.build()))
        self.prompt = plan_run.build_prompt(self.a, MODEL_SONNET, "goal text")

    def test_task_command_has_no_paths_flag(self):
        self.assertNotIn("--paths p1,p2 --test", self.prompt)
        self.assertIn("--done DONE", self.prompt)
        self.assertIn("--test TEST", self.prompt)

    def test_task_command_shows_optional_also_and_no_wave(self):
        self.assertIn("[--also ALSO]", self.prompt)
        self.assertNotIn("[--wave WAVE]", self.prompt)

    def test_checklist_has_done_and_test_bullet_not_old_paths_bullet(self):
        self.assertIn("- Done and Test: name every file the task edits", plan_run.BRIEF_CHECKLIST)
        self.assertNotIn("- Predicted paths: every file the task edits", plan_run.BRIEF_CHECKLIST)
        self.assertNotIn("- Affected tests line:", plan_run.BRIEF_CHECKLIST)
        self.assertNotIn("- Wave and depends:", plan_run.BRIEF_CHECKLIST)
        self.assertIn("The script writes Predicted paths and Affected tests", plan_run.BRIEF_CHECKLIST)

    def test_checklist_speaks_of_depends_only_no_wave_word(self):
        for word in ("wave", "Wave", "rewave"):
            with self.subTest(word=word):
                self.assertNotIn(word, plan_run.BRIEF_CHECKLIST)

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
