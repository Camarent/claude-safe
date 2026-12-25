"""Later-clear-7 gates: the gate commands exist in the project dev script, and the parallel_hint_gap setting resolves through the configuration facade."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import PARALLEL_HINT_GAP_DEFAULT, PARALLEL_HINT_GAP_KEY

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_SCRIPT = REPO_ROOT / "scripts" / "dev.sh"
GATE_CASES = ("check", "ccn", "cov")  # gate commands the stage merge gate runs through scripts/dev.sh


class GateCommandsExist(unittest.TestCase):
    def test_each_gate_command_has_a_case_in_the_dev_script(self):
        text = DEV_SCRIPT.read_text(encoding="utf-8")
        for gate in GATE_CASES:
            with self.subTest(gate=gate):
                self.assertTrue(
                    any(line.lstrip().startswith(f"{gate})") for line in text.splitlines()),
                    f"scripts/dev.sh has no `{gate})` case",
                )


class ParallelHintGapSetting(unittest.TestCase):
    def test_key_resolves_through_the_facade(self):
        self.assertEqual(PARALLEL_HINT_GAP_KEY, "parallel_hint_gap")

    def test_default_is_zero(self):
        self.assertEqual(PARALLEL_HINT_GAP_DEFAULT, 0)


if __name__ == "__main__":
    unittest.main()
