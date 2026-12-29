"""plan_gate_cmd.task_gate_problems: a task whose Test or Done line runs a gate command of the project outside quotes is a `full-gate:` error naming the task; a tier command and a gate command inside quotes are clean."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_gate_cmd
from tests.support.tmpdirs import tracked_mkdtemp

CFG = {
    "gates": [{"name": "check", "cmd": "scripts/dev.sh check"}],
    "gates_final": [{"name": "cov", "cmd": "scripts/dev.sh cov --cov-xml coverage.xml"}],
}
TID = "task-1"
PREDICTED = "Predicted paths: src/widget.py\n"
TAIL = "Pattern: src/widget.py:1\n\nReply in 3 lines: files changed, test result, ESCALATE.\n"


class TaskGateProblemsTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        with open(os.path.join(self.root, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({"gates": CFG["gates"], "gates_final": CFG["gates_final"]}, f)

    def stage_problems(self, body, tid=TID):
        """-> the check_stage problems of a one-task stage whose task file is BODY."""
        Path(self.d, "TASKS.md").write_text(f"## Tasks\n- [ ] {tid} stage - owner: haiku - review: wave W1, haiku\n", encoding="utf-8")
        Path(self.d, tid + ".md").write_text(f"# {tid}\n{body}", encoding="utf-8")
        return plan_check_stage.check_stage(self.d, repo=self.root)[1]

    def task(self, body, tid=TID):
        Path(self.d, tid + ".md").write_text(body, encoding="utf-8")
        return plan_gate_cmd.task_gate_problems(self.d, [{"id": tid}], CFG)

    def test_test_line_running_project_check_is_error_naming_task(self):
        probs = self.task(PREDICTED + "Test: cs-qrun -- scripts/dev.sh check\nDone: C1 ok.\n" + TAIL)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("full-gate: task-1:"))
        self.assertIn("`check`", probs[0])

    def test_check_stage_reports_full_gate_line(self):
        probs = self.stage_problems(PREDICTED + "Test: cs-qrun -- scripts/dev.sh check\nDone: C1 ok.\n" + TAIL)
        self.assertIn("full-gate: task-1: runs the full gate `check`", " ".join(probs))

    def test_test_line_running_final_gate_is_error(self):
        probs = self.task(PREDICTED + "Test: cs-qrun -- scripts/dev.sh cov --cov-xml coverage.xml\nDone: C1 ok.\n" + TAIL)
        self.assertEqual(len(probs), 1)
        self.assertIn("`cov`", probs[0])

    def test_done_line_running_gate_is_error(self):
        probs = self.task(PREDICTED + "Test: cs-qrun -- pytest src/widget.py\nDone: C1 scripts/dev.sh check exits 0.\n" + TAIL)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("full-gate: task-1:"))

    def test_done_block_of_several_lines_is_error_on_later_line(self):
        body = PREDICTED + "Test: cs-qrun -- pytest src/widget.py\nDone: C1 the widget test passes.\n  C2 scripts/dev.sh check exits 0.\n" + TAIL
        probs = self.task(body)
        self.assertEqual(len(probs), 1)
        self.assertIn("`check`", probs[0])

    def test_tier_command_is_clean(self):
        self.assertEqual(self.task(PREDICTED + "Test: cs-qrun -- scripts/dev.sh pytest src/widget.py\nDone: C1 ok.\n" + TAIL), [])

    def test_gate_command_inside_quotes_is_clean(self):
        body = PREDICTED + 'Test: cs-qrun -- grep -c "scripts/dev.sh check" docs/notes.md\nDone: C1 ok.\n' + TAIL
        self.assertEqual(self.task(body), [])


if __name__ == "__main__":
    unittest.main()
