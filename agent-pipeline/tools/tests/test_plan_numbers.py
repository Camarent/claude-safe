"""cs-numbers on planning: its share of the cost, the sessions by model, failed plan commands and the pipeline source a planner read."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration.paths import TOOLS_DIR
from retro import plan_numbers
from tests.support.tmpdirs import tracked_mkdtemp

ROWS = [
    {"id": "plan", "agent": "architect", "model": "sonnet", "cost_usd": 1.0, "sid": "one"},
    {"id": "plan-fix", "agent": "architect", "model": "sonnet", "cost_usd": 0.5, "sid": "gone"},
    {"id": "plan-review", "agent": "plan-reviewer", "model": "haiku", "cost_usd": 0.5, "sid": "two"},
    {"id": "a7", "agent": "architect", "model": "opus", "cost_usd": 3.0, "task": "fix-plan-1", "sid": "two"},
]
CALLS = [
    ({"command": "cs-plan task --stage s"}, "refused", True),
    ({"command": f"python3 -I {TOOLS_DIR}/plan.py check --stage s"}, [{"type": "text", "text": "OK"}], False),
    ({"command": f"sed -n 1,9p {TOOLS_DIR}/pipeline/plan_edges.py"}, "x" * 30, False),
    ({"command": f"grep -n def {TOOLS_DIR}/plan.py"}, "x" * 20, False),
    ({"command": "cat src/a.py"}, "y" * 50, False),
]


class PlanNumbers(unittest.TestCase):
    def setUp(self):
        self.path = Path(tracked_mkdtemp(), "one.jsonl")
        rows = []
        for n, (call, answer, failed) in enumerate(CALLS):
            use = {"type": "tool_use", "id": f"c{n}", "name": "Bash", "input": call}
            result = {"type": "tool_result", "tool_use_id": f"c{n}", "content": answer, "is_error": failed}
            rows += [{"message": {"content": [use]}}, {"message": {"content": [use]}}, {"message": {"content": [result]}}]  # a call may be logged twice
        self.path.write_text("".join(json.dumps(r) + "\n" for r in [*rows, *rows]), encoding="utf-8")  # and a whole exchange too

    def numbers(self, rows):
        return plan_numbers.numbers(rows, 10.0, lambda r: r["model"], {"one": str(self.path)}.get)

    def test_planning_is_counted_and_a_fix_plan_is_not(self):
        n = self.numbers(ROWS)
        self.assertEqual((n["usd"], n["share"]), (2.0, 0.2))
        self.assertEqual(n["by_model"], {"sonnet": {"usd": 1.5, "sessions": 2}, "haiku": {"usd": 0.5, "sessions": 1}})
        self.assertEqual((n["plan_tool_calls"], n["plan_tool_failed"]), (2, 1))
        self.assertEqual((n["chars_read"], n["chars_pipeline_source"]), (100, 50))

    def test_the_rows_of_the_table(self):
        cells = plan_numbers.cells(self.numbers(ROWS))
        self.assertEqual(cells["cost"], "$2.00 (20% of the total)")
        self.assertEqual(cells["on sonnet"], "$1.50, 2 sessions")
        self.assertEqual(cells["failed plan commands"], "1 of 2 (partial: 1 of 2 transcripts)")
        self.assertEqual(cells["characters the planner read"], "100, 50 of them pipeline source (partial: 1 of 2 transcripts)")
        cells = plan_numbers.cells(self.numbers([ROWS[0], ROWS[2]]))
        self.assertEqual((cells["failed plan commands"], cells["characters the planner read"]), ("1 of 2", "100, 50 of them pipeline source"))

    def test_no_planning_and_no_transcript(self):
        self.assertEqual(plan_numbers.cells(self.numbers(ROWS[3:])), {})
        self.assertEqual(list(plan_numbers.cells(self.numbers(ROWS[2:3]))), ["cost", "on haiku"])
        for rows in (ROWS[1:2], [{**ROWS[1], "sid": None}]):
            cells = plan_numbers.cells(self.numbers(rows))
            self.assertEqual((cells["failed plan commands"], cells["characters the planner read"]), ("not recorded", "not recorded"))


if __name__ == "__main__":
    unittest.main()
