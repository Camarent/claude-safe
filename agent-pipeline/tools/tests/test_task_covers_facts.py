"""Covers header for the other prose facts: is_per_file_task, asks_no_line_cites, says_mock and says_subprocess let a valid header decide; the prose is read only when the header is absent or invalid."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import no_line_cites, plan_e2e, plan_rules, plan_rules_done

PER_FILE_PROSE = "Goal: decide for each file in the corpus"
PER_FILE_DONE = "Done: C1: every file in the corpus is decided"
UNIT_PROSE = "Goal: check the helper value"
UNIT_DONE = "Done: C1: the helper returns the right value; proven by test_helper.py"
NO_CITE_DONE = "Done: C1: the summary names no line cites; proven by test_helper.py"
NO_CITE_VALUE = "C1: the summary names no line cites; proven by test_helper.py"  # a Done value without its field name
MOCK_PROSE = "Goal: mock the gateway in the flow"
SUBPROCESS_TEST = "Test: cs-qrun -- pytest test_runner.py subprocess"


def _task(*header_and_lines: str) -> str:
    return "# task-1: Example\n" + "\n".join(header_and_lines) + "\nTest: cs-qrun -- pytest x.py\n"


class PerFileFactTest(unittest.TestCase):
    def test_header_per_file_true_without_prose(self):
        self.assertTrue(plan_rules.is_per_file_task(_task("Covers: per_file", UNIT_PROSE, UNIT_DONE)))

    def test_header_none_false_with_prose(self):
        self.assertFalse(plan_rules.is_per_file_task(_task("Covers: none", PER_FILE_PROSE, PER_FILE_DONE)))

    def test_header_other_value_false_with_prose(self):
        self.assertFalse(plan_rules.is_per_file_task(_task("Covers: mock", PER_FILE_PROSE, PER_FILE_DONE)))

    def test_absent_header_reads_prose(self):
        self.assertTrue(plan_rules.is_per_file_task(_task(PER_FILE_PROSE, PER_FILE_DONE)))
        self.assertFalse(plan_rules.is_per_file_task(_task(UNIT_PROSE, UNIT_DONE)))

    def test_unknown_value_reads_prose(self):
        self.assertTrue(plan_rules.is_per_file_task(_task("Covers: per_file, bogus", PER_FILE_PROSE, PER_FILE_DONE)))
        self.assertFalse(plan_rules.is_per_file_task(_task("Covers: bogus", UNIT_PROSE, UNIT_DONE)))

    def test_retry_addendum_keeps_header_result(self):
        self.assertTrue(plan_rules.is_per_file_task(_task("Covers: per_file", UNIT_PROSE, UNIT_DONE, "## ADDENDUM", PER_FILE_PROSE)))
        self.assertFalse(plan_rules.is_per_file_task(_task("Covers: none", PER_FILE_PROSE, PER_FILE_DONE, "## ADDENDUM", PER_FILE_PROSE)))


class NoLineCitesFactTest(unittest.TestCase):
    def test_header_no_line_cites_true_without_ask(self):
        self.assertTrue(no_line_cites.asks_no_line_cites(_task("Covers: no_line_cites", UNIT_DONE), UNIT_DONE))

    def test_header_none_false_with_ask(self):
        self.assertFalse(no_line_cites.asks_no_line_cites(_task("Covers: none", NO_CITE_DONE), NO_CITE_VALUE))

    def test_absent_header_reads_done_ask(self):
        self.assertTrue(no_line_cites.asks_no_line_cites(_task(NO_CITE_DONE), NO_CITE_VALUE))
        self.assertFalse(no_line_cites.asks_no_line_cites(_task(UNIT_DONE), UNIT_DONE.removeprefix("Done: ")))

    def test_unknown_value_reads_done_ask(self):
        self.assertTrue(no_line_cites.asks_no_line_cites(_task("Covers: bogus", NO_CITE_DONE), NO_CITE_VALUE))
        self.assertFalse(no_line_cites.asks_no_line_cites(_task("Covers: bogus", UNIT_DONE), UNIT_DONE.removeprefix("Done: ")))

    def test_retry_addendum_keeps_header_result(self):
        text = _task("Covers: no_line_cites", UNIT_DONE, "## ADDENDUM", NO_CITE_DONE)
        self.assertTrue(no_line_cites.asks_no_line_cites(text, NO_CITE_VALUE))
        text = _task("Covers: none", NO_CITE_DONE, "## ADDENDUM", NO_CITE_DONE)
        self.assertFalse(no_line_cites.asks_no_line_cites(text, NO_CITE_VALUE))


class MockFactTest(unittest.TestCase):
    def test_header_mock_true_without_prose(self):
        self.assertTrue(plan_e2e.says_mock(_task("Covers: mock", UNIT_PROSE, UNIT_DONE)))

    def test_header_none_false_with_prose(self):
        self.assertFalse(plan_e2e.says_mock(_task("Covers: none", MOCK_PROSE, UNIT_DONE)))

    def test_header_other_value_false_with_prose(self):
        self.assertFalse(plan_e2e.says_mock(_task("Covers: e2e", MOCK_PROSE, UNIT_DONE)))

    def test_absent_header_reads_prose(self):
        self.assertTrue(plan_e2e.says_mock(_task(MOCK_PROSE, UNIT_DONE)))
        self.assertFalse(plan_e2e.says_mock(_task(UNIT_PROSE, UNIT_DONE)))

    def test_unknown_value_reads_prose(self):
        self.assertTrue(plan_e2e.says_mock(_task("Covers: mock, bogus", MOCK_PROSE, UNIT_DONE)))
        self.assertFalse(plan_e2e.says_mock(_task("Covers: bogus", UNIT_PROSE, UNIT_DONE)))

    def test_retry_addendum_keeps_header_result(self):
        self.assertTrue(plan_e2e.says_mock(_task("Covers: mock", UNIT_PROSE, UNIT_DONE, "## ADDENDUM", MOCK_PROSE)))
        self.assertFalse(plan_e2e.says_mock(_task("Covers: none", MOCK_PROSE, UNIT_DONE, "## ADDENDUM", MOCK_PROSE)))


class SubprocessFactTest(unittest.TestCase):
    def test_header_subprocess_true_without_test_prose(self):
        self.assertTrue(plan_rules_done.says_subprocess(_task("Covers: subprocess", UNIT_PROSE, UNIT_DONE)))

    def test_header_none_false_with_test_prose(self):
        self.assertFalse(plan_rules_done.says_subprocess(_task("Covers: none", SUBPROCESS_TEST, UNIT_DONE)))

    def test_header_other_value_false_with_test_prose(self):
        self.assertFalse(plan_rules_done.says_subprocess(_task("Covers: mock", SUBPROCESS_TEST, UNIT_DONE)))

    def test_absent_header_reads_test_prose(self):
        self.assertTrue(plan_rules_done.says_subprocess(_task(SUBPROCESS_TEST, UNIT_DONE)))
        self.assertFalse(plan_rules_done.says_subprocess(_task(UNIT_PROSE, UNIT_DONE)))

    def test_unknown_value_reads_test_prose(self):
        self.assertTrue(plan_rules_done.says_subprocess(_task("Covers: bogus", SUBPROCESS_TEST, UNIT_DONE)))
        self.assertFalse(plan_rules_done.says_subprocess(_task("Covers: bogus", UNIT_PROSE, UNIT_DONE)))

    def test_retry_addendum_keeps_header_result(self):
        self.assertTrue(plan_rules_done.says_subprocess(_task("Covers: subprocess", UNIT_PROSE, UNIT_DONE, "## ADDENDUM", SUBPROCESS_TEST)))
        self.assertFalse(plan_rules_done.says_subprocess(_task("Covers: none", SUBPROCESS_TEST, UNIT_DONE, "## ADDENDUM", SUBPROCESS_TEST)))


if __name__ == "__main__":
    unittest.main()
