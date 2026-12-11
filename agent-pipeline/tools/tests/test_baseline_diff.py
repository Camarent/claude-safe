"""baseline_diff: a key with more hits than its count fails, fewer hits fail too, equal counts pass; the baseline file reads and writes `key TAB n` lines."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import baseline_diff

KEY_A = baseline_diff.hit_line("ruff-PLR2004", "a/x.py", "f")
KEY_B = baseline_diff.hit_line("ruff-PLR2004", "b/y.py", "g")


class CompareTest(unittest.TestCase):
    def test_equal_counts_pass(self):
        new, gone = baseline_diff.compare([KEY_A, KEY_B], {KEY_A: 1, KEY_B: 1})
        self.assertEqual((new, gone), ([], []))

    def test_one_new_hit_fails(self):
        new, gone = baseline_diff.compare([KEY_A, KEY_B], {KEY_A: 1})
        self.assertEqual(new, [KEY_B])
        self.assertEqual(gone, [])

    def test_one_gone_hit_fails(self):
        new, gone = baseline_diff.compare([KEY_A], {KEY_A: 1, KEY_B: 1})
        self.assertEqual(new, [])
        self.assertEqual(gone, [KEY_B])

    def test_second_hit_of_a_baselined_key_is_new(self):
        new, gone = baseline_diff.compare([KEY_A, KEY_A], {KEY_A: 1})
        self.assertEqual(new, [KEY_A])
        self.assertEqual(gone, [])

    def test_lower_hit_count_than_baseline_is_gone(self):
        new, gone = baseline_diff.compare([KEY_A], {KEY_A: 2})
        self.assertEqual(new, [])
        self.assertEqual(gone, [KEY_A])

    def test_report_names_new_and_gone_hits(self):
        lines = baseline_diff.report([KEY_B], [KEY_A], "rule")
        self.assertEqual(len(lines), 2)
        self.assertIn("not in baseline", lines[0])
        self.assertIn("take the line out", lines[1])


class FileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "baseline.txt")

    def test_header_and_blank_lines_are_ignored(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("# header\n\n" + KEY_A + "\t1\n# note\n\n")
        self.assertEqual(baseline_diff.read(self.path), {KEY_A: 1})

    def test_line_without_count_raises(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(KEY_A + "\n")
        with self.assertRaises(ValueError):
            baseline_diff.read(self.path)

    def test_missing_file_reads_empty(self):
        self.assertEqual(baseline_diff.read(self.path), {})

    def test_write_then_read_round_trips_counts(self):
        baseline_diff.write(self.path, [KEY_B, KEY_A, KEY_A], "generated\nby test")
        self.assertEqual(baseline_diff.read(self.path), {KEY_A: 2, KEY_B: 1})
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(fh.readline(), "# generated\n")
            self.assertEqual(fh.readline(), "# by test\n")
            self.assertEqual(fh.readline(), KEY_A + "\t2\n")


if __name__ == "__main__":
    unittest.main()
