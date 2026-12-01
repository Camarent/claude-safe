"""check_bakeoff_result: the Large 4 report passes only with one valid row, the no-call line and no live claim."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import check_bakeoff_result as cbr

HEADER = "| run | model | gate pass | tokens | cost | time | steps | denied | failed | files_read | cause |"
SEP = "|-----|-------|-----------|--------|------|------|-------|--------|--------|------------|-------|"
ROW = "| 1 | mistral-large-4-0 | yes | 1200 | 0.01 | 42s | 4 | 0 | 0 | 2 | ok |"
NO_CALL = "Real model calls in this task: none"


def report(row: str = ROW, header: str = HEADER, extra: str = NO_CALL) -> str:
    return f"# Large 4 validation\n\n{header}\n{SEP}\n{row}\n\n{extra}\n"


class CheckTests(unittest.TestCase):
    def test_valid_report_has_no_problems(self):
        self.assertEqual(cbr.check(report()), [])

    def test_wrong_model_is_a_problem(self):
        row = ROW.replace("mistral-large-4-0", "deepseek-v4-1-flash-1017")
        problems = cbr.check(report(row=row))
        self.assertEqual(len(problems), 1)
        self.assertIn("model must be mistral-large-4-0", problems[0])

    def test_patched_model_constant_flags_the_valid_row(self):
        # mutation: MODEL flipped to another id; the valid row must now fail the model check
        with mock.patch.object(cbr, "MODEL", "mistral-large-9-9"):
            problems = cbr.check(report())
        self.assertTrue(any("model must be mistral-large-9-9" in p for p in problems))

    def test_empty_cell_is_a_problem(self):
        row = ROW.replace("| 42s |", "|  |")
        problems = cbr.check(report(row=row))
        self.assertIn("row 1: empty cell in column time", problems)

    def test_not_measured_cell_is_allowed(self):
        row = ROW.replace("| 0.01 |", "| not measured |")
        self.assertEqual(cbr.check(report(row=row)), [])

    def test_missing_required_column_is_a_problem(self):
        header = HEADER.replace(" cost |", "")
        problems = cbr.check(report(header=header))
        self.assertIn("missing required column: cost", problems)

    def test_missing_no_call_line_is_a_problem(self):
        problems = cbr.check(report(extra="Nothing here."))
        self.assertIn(f"missing statement: {NO_CALL!r}", problems)

    def test_live_claim_line_is_a_problem(self):
        problems = cbr.check(report(extra=NO_CALL + "\nsource: live"))
        self.assertIn("report claims a live run: 'source: live'", problems)

    def test_live_yes_line_is_a_problem(self):
        problems = cbr.check(report(extra="Real model calls in this task: yes"))
        self.assertTrue(any("claims a live run" in p for p in problems))

    def test_table_rows_without_table_returns_empty(self):
        self.assertEqual(cbr.table_rows("no table here\njust text\n"), ([], []))
        self.assertEqual(cbr.check("no table here"), ["no results table found"])


if __name__ == "__main__":
    unittest.main()
