"""Later-clear-7 gates: the gate commands exist in the project dev script."""

import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
