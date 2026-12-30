"""Agent and planner rule text: research evidence, mutation checks, test root, end-to-end wording, no CPU stress.

The agent prompts have no code under test: their rule text is the artifact, so these tests check the rule text
(each phrase is a rule the agent must keep). Rules stay generic: no project path or name in them.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PIPELINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AGENTS = os.path.join(PIPELINE, "agents")
PRACTICES = os.path.join(PIPELINE, "practices")
PROJECT_NAME = "claude-safe"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def rule_lines(text, *terms):
    """Lines of text that hold every term (case-insensitive)."""
    return [line for line in text.splitlines() if all(t.lower() in line.lower() for t in terms)]


class AgentRuleText(unittest.TestCase):
    def setUp(self):
        self.architect = read(os.path.join(AGENTS, "architect.md"))
        self.dev = read(os.path.join(AGENTS, "dev.md"))
        self.reviewer = read(os.path.join(AGENTS, "reviewer.md"))

    def test_c1_research_with_vanishing_evidence_allows_not_recoverable(self):
        self.assertTrue(rule_lines(self.architect, "not recoverable", "evidence"))

    def test_c2_dev_reports_a_mutation_that_stays_green(self):
        self.assertTrue(rule_lines(self.dev, "mutation", "stays green"))

    def test_dev_reports_a_red_gate_it_cannot_fix_as_blocked(self):
        self.assertTrue(rule_lines(self.dev, "red on the base", "BLOCKED: <gate>: <test>"))
        self.assertNotIn("pre-existing red", self.dev)

    def test_known_reds_go_into_one_task(self):
        for path in (os.path.join(PIPELINE, "ORCHESTRATOR.md"), os.path.join(AGENTS, "architect", "rare-rules.md")):
            self.assertTrue(rule_lines(read(path), "--known-red", "all known reds go into one task"), path)

    def test_c3_new_preflight_or_gate_runs_full_unit_suite(self):
        self.assertTrue(rule_lines(self.architect, "preflight", "full unit suite"))

    def test_c4_front_end_test_runs_where_runner_config_is(self):
        self.assertTrue(rule_lines(self.architect, "runner config", "environment flag"))

    def test_c5_ui_stage_final_done_says_end_to_end_server_or_browser(self):
        self.assertTrue(rule_lines(self.architect, "end-to-end", "server", "browser"))

    def test_c6_architect_dev_reviewer_forbid_cpu_burners_and_busy_loops(self):
        for text in (self.architect, self.dev, self.reviewer):
            self.assertTrue(rule_lines(text, "CPU burner", "busy loop"))

    def test_c6_planner_never_asks_for_repeats_under_stress(self):
        self.assertTrue(rule_lines(self.architect, "repeats", "stress"))

    def test_c8_dev_writes_report_prose_below_verdict_line(self):
        self.assertTrue(rule_lines(self.dev, "report-prose", "VERDICT"))

    def test_c8_reviewer_never_fails_missing_report_prose(self):
        self.assertTrue(rule_lines(self.reviewer, "report-prose", "never a FAIL"))

    def test_c9_planner_rules_name_guard_done_kinds_exclusion_and_trap(self):
        planning = read(os.path.join(PRACTICES, "planning.md"))
        for text in (self.architect, planning):
            self.assertTrue(rule_lines(text, "test_subprocess_env_home", "home-path gate"))
            self.assertTrue(rule_lines(text, "Done", "kinds", "not a start check"))
            self.assertTrue(rule_lines(text, "bare copy", "exclusion"))
            self.assertTrue(rule_lines(text, "suite-wide trap", "before the final run"))

    def test_c7_agent_rules_name_no_project(self):
        for text in (self.architect, self.dev, self.reviewer):
            self.assertNotIn(PROJECT_NAME, text)


if __name__ == "__main__":
    unittest.main()
