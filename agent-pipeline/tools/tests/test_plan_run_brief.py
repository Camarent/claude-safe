"""plan_run.build_prompt: the architect brief carries the plan.py check checklist and tells the architect to run `check`; the subcommand syntax comes from the plan.py parser."""

import argparse
import os
import re
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, cli_plan, plan_run, plan_syntax
from pipeline.configuration import MODEL_SONNET, VIBE_PATH_RULE
from pipeline.plan_check_feature import GATE_RE

MARKER = "CHECKLIST"


def _subparser(parser, name):
    return next(act for act in parser._actions if isinstance(act, argparse._SubParsersAction)).choices[name]


def _option_strings(sub):
    return [
        opt for act in sub._actions if not isinstance(act, argparse._HelpAction) and act.help != argparse.SUPPRESS for opt in act.option_strings
    ]  # a hidden option is not offered


class BuildPromptChecklist(unittest.TestCase):
    def setUp(self):
        self.a = SimpleNamespace(feature="f", dir=".", usage=plan_syntax.usage_text(cli_plan.build()))

    def prompt(self):
        return plan_run.build_prompt(self.a, MODEL_SONNET, "goal text")

    def test_prompt_holds_checklist_and_check_instruction(self):
        p = self.prompt()
        self.assertIn(MARKER, p)
        self.assertIn("Test line", p)
        self.assertIn("Affected tests", p)
        self.assertIn("Predicted paths", p)
        self.assertIn("depends", p)
        self.assertIn(f"`{plan_run.PLAN} check`", p)
        self.assertIn("goal text", p)

    def test_every_gate_reason_of_the_brief_is_one_the_plan_check_accepts(self):
        reasons = self.prompt().split("the reason is exactly one of: ", 1)[1].split(' ("', 1)[0].split(", ")
        [group] = re.findall(r"\(([^)]*)\)", GATE_RE.pattern)
        accepted = group.split("|")
        self.assertEqual(sorted(reasons), sorted(accepted))
        for reason in reasons:
            with self.subTest(reason=reason):
                self.assertTrue(GATE_RE.match(f"gate: {reason}"))

    def test_checklist_is_one_module_constant(self):
        self.assertIn(plan_run.BRIEF_CHECKLIST, self.prompt())

    def test_dropping_the_constant_removes_the_checklist(self):
        # mutation check: without the constant in build_prompt the marker is gone
        with mock.patch.object(plan_run, "BRIEF_CHECKLIST", ""):
            self.assertNotIn(MARKER, self.prompt())

    def test_prompt_holds_the_vibe_path_rule_from_the_shared_constant(self):
        self.assertIn(VIBE_PATH_RULE, self.prompt())

    def test_dropping_the_path_rule_removes_it_from_the_prompt(self):
        # mutation check: without VIBE_PATH_RULE in build_prompt the shared sentence is gone
        with mock.patch.object(plan_run, "VIBE_PATH_RULE", ""):
            self.assertNotIn(VIBE_PATH_RULE, self.prompt())

    def test_prompt_holds_every_option_of_stage_init_task_and_check(self):
        p = self.prompt()
        parser = cli_plan.build()
        for name in plan_syntax.SUBCOMMANDS:
            for opt in _option_strings(_subparser(parser, name)):
                with self.subTest(subcommand=name, option=opt):
                    self.assertIn(opt, p)

    def test_usage_line_names_each_subcommand(self):
        usage = plan_syntax.usage_text(cli_plan.build())
        for name in plan_syntax.SUBCOMMANDS:
            with self.subTest(subcommand=name):
                self.assertIn(f"{plan_syntax.PLAN} {name} ", usage)

    def test_fake_option_added_to_the_parser_shows_in_the_usage(self):
        parser = cli_plan.build()
        _subparser(parser, "task").add_argument("--fake-probe", default="")
        self.assertIn("[--fake-probe FAKE_PROBE]", plan_syntax.usage_text(parser))


class PlanPromptSyntax(unittest.TestCase):
    def test_planner_prompt_holds_the_parser_usage(self):
        a = argparse.Namespace(dir=".", feature="f")
        phase = {"dir": "01-a", "goal": "goal of a", "paths": ["src/a"], "done_when": "true"}
        self.assertIn(plan_syntax.usage_text(cli_plan.build()), cli_feature.plan_prompt(a, phase))


if __name__ == "__main__":
    unittest.main()
