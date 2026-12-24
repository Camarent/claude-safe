"""gate_timing.growth_lines: gate seconds against the gate_time_growth baselines, with synthetic settings (no project file read)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ConfigError
from pipeline.gate_timing import growth_lines


class TestGrowthLimit(unittest.TestCase):
    def test_at_the_limit_passes(self):
        lines = growth_lines({"unit": 125}, {"baseline_s": {"unit": 100}, "max_pct": 25})
        self.assertEqual(lines[0][1], False)

    def test_one_second_over_the_limit_fails(self):
        lines = growth_lines({"unit": 126}, {"baseline_s": {"unit": 100}, "max_pct": 25})
        self.assertEqual(lines[0][1], True)

    def test_line_states_seconds_baseline_and_signed_growth(self):
        lines = growth_lines({"unit": 110}, {"baseline_s": {"unit": 100}, "max_pct": 25})
        self.assertEqual(lines, [("gate time unit: 110s, baseline 100s, +10% (max +25%)", False)])

    def test_missing_max_pct_uses_default_of_25(self):
        over = growth_lines({"unit": 126}, {"baseline_s": {"unit": 100}})
        at_limit = growth_lines({"unit": 125}, {"baseline_s": {"unit": 100}})
        self.assertEqual((over[0][1], at_limit[0][1]), (True, False))

    def test_empty_baseline_returns_nothing(self):
        self.assertEqual(growth_lines({"unit": 999}, {"baseline_s": {}, "max_pct": 25}), [])


class TestGrowthConfigErrors(unittest.TestCase):
    def test_baseline_name_not_among_gates_raises(self):
        with self.assertRaises(ConfigError):
            growth_lines({"unit": 100}, {"baseline_s": {"merge": 100}, "max_pct": 25})

    def test_non_number_baseline_raises(self):
        with self.assertRaises(ConfigError):
            growth_lines({"unit": 100}, {"baseline_s": {"unit": "100"}, "max_pct": 25})

    def test_non_positive_baseline_raises(self):
        with self.assertRaises(ConfigError):
            growth_lines({"unit": 100}, {"baseline_s": {"unit": 0}, "max_pct": 25})

    def test_non_number_max_pct_raises(self):
        with self.assertRaises(ConfigError):
            growth_lines({"unit": 100}, {"baseline_s": {"unit": 100}, "max_pct": "25"})


if __name__ == "__main__":
    unittest.main()
