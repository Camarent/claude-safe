"""Agent rule text: audit findings name the whole class, stale tests, fixed call counts, and what a reviewer never fails.

The agent prompts have no code under test: each test checks that one rule line stays in its agent file.
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.report_write import task_report

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")


def read(name):
    with open(os.path.join(AGENTS, name + ".md"), encoding="utf-8") as f:
        return f.read()


class AuditAndReviewRules(unittest.TestCase):
    def assert_rule(self, agent, *terms):
        """One line of AGENT's file holds every one of TERMS (case-insensitive)."""
        lines = [line for line in read(agent).lower().splitlines() if all(t.lower() in line for t in terms)]
        self.assertTrue(lines, f"{agent}.md: no line with {terms}")

    def test_every_auditor_names_the_whole_class_of_a_finding(self):
        for agent in ("arch-auditor", "sec-auditor", "freshness-auditor", "ux-reviewer"):
            with self.subTest(agent=agent):
                self.assert_rule(agent, "blocker or should-fix finding names the whole class (a nit names its one place)", "every", "form")

    def test_the_planner_tests_every_member_of_the_class(self):
        self.assert_rule("architect", "audit fix:", "blocker or should-fix", "class", "every place and form", "each its own `Done:` item with a test")

    def test_every_auditor_and_the_examiner_show_a_report_the_command_takes(self):
        asked = {
            "arch-auditor": ("A2", "A1"),
            "sec-auditor": ("S2", "S1"),
            "ux-reviewer": ("U2", "U1"),
            "freshness-auditor": ("D2", "D1"),
            "examiner": ("E2", "E1"),
        }
        for agent, ids in asked.items():
            text = read(agent)
            (example,) = re.findall(r"^  `(\{\"verdict\".*\})`$", text, re.M)
            step = "audit-exam-L7-2" if agent == "examiner" else "audit-x-2"
            rows = [{"id": i, "audit": "audit-x", "severity": "wrong", "place": "", "text": "x"} for i in ids]
            with self.subTest(agent=agent):
                self.assertIn("VERDICT: FIXES", task_report(f"{example}\na.py:3 what is wrong", agent, step, rows))
                self.assertTrue(agent == "examiner" or "`~/.claude/practices/audits.md`" in text)

    def test_the_shared_rule_of_the_finding_ids_stands_in_the_audit_practice(self):
        path = os.path.join(AGENTS, "..", "practices", "audits.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for word in ("`id`", "`earlier`", "`fixed`", "`open`", "`wrong finding`", "critical and high are `wrong`, medium is `risky`"):
            self.assertIn(word, text)

    def test_the_planner_answers_each_finding_and_nothing_else(self):
        self.assert_rule("architect", "audit-fix plan:", "`answers: <audit>/<id>`", "`dropped`", "`fix-extra:`", "a small note gets no task", "drop-task")

    def test_the_freshness_audit_reports_tests_the_change_made_stale(self):
        self.assert_rule("freshness-auditor", "each test the change made stale", "`FIXES`", "behaviour the diff removed")

    def test_the_arch_audit_checks_code_only_tests_use_with_a_tool(self):
        self.assert_rule("arch-auditor", "run it again without the test paths", "vulture", "used only by tests")

    def test_a_fixed_call_count_states_the_partial_failure_case(self):
        self.assert_rule("architect", "fixes a call count", "partial-failure case", "cannot both hold")
        self.assert_rule("plan-reviewer", "fixes a call count", "partial-failure case", "is a GAP")

    def test_a_change_that_turns_a_red_gate_green_is_in_scope(self):
        self.assert_rule("reviewer", "red gate or affected test green is in scope", "stage branch")

    def test_a_file_mode_change_is_no_finding(self):
        self.assert_rule("reviewer", "file mode change is no finding", "`Mode:`", "exec bit", "shebang")


if __name__ == "__main__":
    unittest.main()
