"""Plan check: a done_when or acceptance line that runs the project's full gate command is an error."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.plan_gate_cmd import full_gate_problem

CFG = {
    "gates": [
        {"name": "check", "cmd": "scripts/dev.sh check"},
        {"name": "dead", "cmd": 'test -z "$(scripts/dev.sh dead)"'},
    ],
    "gates_final": [{"name": "cov", "cmd": "scripts/dev.sh cov --cov-xml coverage.xml"}],
}


class FullGateProblemTest(unittest.TestCase):
    def test_project_check_command_is_an_error(self):
        problem = full_gate_problem("scripts/dev.sh check", CFG) or ""
        self.assertIn("`check`", problem)
        self.assertIn("540 s", problem)

    def test_final_gate_command_is_an_error(self):
        problem = full_gate_problem("scripts/dev.sh cov --cov-xml coverage.xml", CFG) or ""
        self.assertIn("`cov`", problem)

    def test_single_test_file_command_is_fine(self):
        self.assertIsNone(full_gate_problem("scripts/dev.sh pytest agent-pipeline/tools/tests/test_plan_gate_cmd.py", CFG))

    def test_gate_string_inside_quoted_grep_argument_is_a_decoy(self):
        self.assertIsNone(full_gate_problem('grep -c "scripts/dev.sh check" docs/notes.md', CFG))

    def test_gate_string_outside_quotes_after_a_quoted_part_is_an_error(self):
        self.assertIsNotNone(full_gate_problem('grep -c "x" notes.md && scripts/dev.sh check', CFG))


if __name__ == "__main__":
    unittest.main()
