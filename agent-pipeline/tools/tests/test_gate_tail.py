"""gate_tail: the tail of a gate log with coverage warnings dropped and FAIL lines first."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit.gate_tail import gate_tail

WARN = "Coverage.py warning: /x/.coverage: isn't a coverage data file"
SCHEMA = "sqlite3.OperationalError: no such table: coverage_schema"


class GateTailTest(unittest.TestCase):
    def test_fail_line_first_and_no_warning_line(self):
        log = "\n".join([WARN] * 40 + [SCHEMA] * 40 + ["tests/test_a.py::test_x FAILED", "ok line", "last line"])
        got = gate_tail(log, 3).splitlines()
        self.assertEqual(got[0], "tests/test_a.py::test_x FAILED")
        self.assertEqual(got[1:], ["ok line", "last line"])
        self.assertFalse(any("coverage" in line.lower() for line in got))

    def test_fail_word_alone_counts(self):
        log = "step 1\nFAIL: check\nstep 3\nstep 4"
        self.assertEqual(gate_tail(log, 2).splitlines(), ["FAIL: check", "step 4"])

    def test_zero_or_negative_n_is_empty(self):
        log = "FAILED one\nline two"
        self.assertEqual(gate_tail(log, 0), "")
        self.assertEqual(gate_tail(log, -4), "")

    def test_no_fail_keeps_plain_last_n_tail(self):
        log = "\n".join(f"line {i}" for i in range(10))
        self.assertEqual(gate_tail(log, 3), "line 7\nline 8\nline 9")

    def test_warning_only_log_is_empty(self):
        self.assertEqual(gate_tail(WARN + "\n" + SCHEMA, 5), "")

    def test_trailing_newlines_are_stripped(self):
        self.assertEqual(gate_tail("a\nb\n\n", 1), "b")


if __name__ == "__main__":
    unittest.main()
