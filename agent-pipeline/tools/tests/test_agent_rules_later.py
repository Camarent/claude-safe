"""Agent rule text, later batch: cache and pin wording, full-output counting, closing-record block, fixer open Done items.

The agent prompts have no code under test: each test checks that one rule line stays in its agent file.
"""

import os
import unittest

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")


def read(name):
    with open(os.path.join(AGENTS, name), encoding="utf-8") as f:
        return f.read()


def rule_lines(text, *terms):
    """Lines of text that hold every term (case-insensitive)."""
    return [line for line in text.splitlines() if all(t.lower() in line.lower() for t in terms)]


class BacklogAgentRules(unittest.TestCase):
    def setUp(self):
        self.architect = read("architect.md")
        self.dev = read("dev.md")
        self.fixer = read("fixer.md")
        self.sec = read("sec-auditor.md")
        self.arch = read("arch-auditor.md")

    def test_c1_architect_cache_reuse_names_record_writer(self):
        self.assertTrue(rule_lines(self.architect, "cache", "record writer"))

    def test_c1_architect_sha256_pin_names_asset_file(self):
        self.assertTrue(rule_lines(self.architect, "sha256", "asset file"))

    def test_c1_architect_counts_findings_from_full_tool_output(self):
        self.assertTrue(rule_lines(self.architect, "full tool output", "before counting"))

    def test_c1_architect_acceptance_checklist_command(self):
        self.assertTrue(rule_lines(self.architect, "cs-plan acceptance --feature F --file P"))

    def test_c1_architect_block_inserts_code_task_before_record_task(self):
        self.assertTrue(rule_lines(self.architect, "record task", "code task"))

    def test_c2_both_auditors_count_from_full_tool_output_not_tail(self):
        for text in (self.sec, self.arch):
            self.assertTrue(rule_lines(text, "full tool output", "shortened tail"))

    def test_c3_dev_closing_record_block_names_the_item(self):
        self.assertTrue(rule_lines(self.dev, "closing-record", "unfixed item", "BLOCKED"))

    def test_c3_dev_record_never_cites_own_job_commit_hashes(self):
        self.assertTrue(rule_lines(self.dev, "record never cites hashes", "job commits"))

    def test_c4_fixer_never_reports_fixed_while_done_item_open(self):
        self.assertTrue(rule_lines(self.fixer, "never report fixed", "Done item", "open"))

    def test_c5_fixer_labels_flaky_only_after_rerun_in_same_layout(self):
        self.assertTrue(rule_lines(self.fixer, "flaky", "same tree layout", "rerun"))

    def test_c5_fixer_flaky_names_cause_of_first_failure(self):
        self.assertTrue(rule_lines(self.fixer, "flaky", "cause of the first failure"))

    def test_c5_fixer_skip_under_ci_is_not_flaky(self):
        self.assertTrue(rule_lines(self.fixer, "CI=1", "not flaky"))
        self.assertTrue(rule_lines(self.fixer, "CI=1", "code or environment"))

    def test_c5_fixer_retry_note_carries_a_path(self):
        self.assertTrue(rule_lines(self.fixer, "flaky", "retry note", "path", "refuses"))


if __name__ == "__main__":
    unittest.main()
