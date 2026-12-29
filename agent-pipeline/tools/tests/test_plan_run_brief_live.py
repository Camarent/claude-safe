"""plan_run.build_prompt: the architect brief tells the architect not to check whether a plan run is still going; the plan run refuses that case itself."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_run, plan_syntax
from pipeline.configuration import MODEL_SONNET


class BuildPromptLiveRunRule(unittest.TestCase):
    def setUp(self):
        self.a = SimpleNamespace(feature="f", dir=".", usage=plan_syntax.usage_text(cli_plan.build()))

    def prompt(self):
        return plan_run.build_prompt(self.a, MODEL_SONNET, "goal text")

    def test_prompt_tells_architect_not_to_check_for_a_live_run(self):
        self.assertIn(plan_run.LIVE_RUN_RULE, self.prompt())

    def test_rule_names_the_no_process_listing_rule(self):
        self.assertIn("Do not check whether a plan run is still going (no process listing)", self.prompt())

    def test_dropping_the_rule_removes_it_from_the_prompt(self):
        # mutation check: without LIVE_RUN_RULE in build_prompt the sentence is gone
        with mock.patch.object(plan_run, "LIVE_RUN_RULE", ""):
            self.assertNotIn("no process listing", self.prompt())


if __name__ == "__main__":
    unittest.main()
