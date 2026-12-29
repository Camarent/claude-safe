"""Golden test: retro_numbers.main over a synthetic stage dir prints exactly the pinned output, the same on the stage base and after the session-scan move.

Pins the session-scan numbers (search calls, lp calls, big Reads, context, units) before and after the scan helpers move out of retro_numbers.
"""

import contextlib
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from retro import retro_numbers as rn
from tests.support.tmpdirs import tracked_mkdtemp

BIG_RESULT = "x" * 40_000  # above RETRO_BIG_READ_CHARS, so the whole-file Read counts as big

GOLDEN = """RETRO-NUMBERS: nothing tripped
-- 1 transcript(s), total 0.0k weighted units; top 8 by cost (kind, description, turns, peak context, units):
   dev           task-1 golden                               2 turns     5k ctx      0.0k
RETRO-ROLE golden-stage dev           sessions 1, cost 0.0k units, search 3, lp 1, nav share 33%
RETRO-ROLE golden-stage reviewer      sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a
RETRO-ROLE golden-stage architect     sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a
RETRO-ROLE golden-stage sec-auditor   sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a
RETRO-ROLE golden-stage arch-auditor  sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a
RETRO-ROLE golden-stage lead          sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a
LEAD-COST stage: $0.00, reason: no lead turns
-- task task-1: 1 session(s), $0.00, 0 with no tool data
   tool            calls  share  est. cost (estimated, not measured per tool)
   Bash                2   50%  $0.00
   Grep                1   25%  $0.00
   Read                1   25%  $0.00
   role dev: Bash 2, Grep 1, Read 1

## Files shared between tasks (script, top 5 by task count, then chain)
- no file is in two tasks

## Vibe failures (script)
- vibe failures: none
"""


def _usage_record(msg_id, text_blocks):
    return {
        "type": "assistant",
        "timestamp": "2026-10-27T10:00:00Z",
        "message": {
            "id": msg_id,
            "model": "claude-haiku-4-5",
            "content": text_blocks,
            "usage": {"input_tokens": 10, "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 0, "output_tokens": 50},
        },
    }


def _tool_use(tool_id, name, inp):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": inp}


def _tool_result(tool_id, text):
    return {"type": "tool_result", "tool_use_id": tool_id, "content": [{"type": "text", "text": text}]}


class RetroNumbersGoldenTest(unittest.TestCase):
    maxDiff = None  # a golden mismatch prints the whole output

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.sub = os.path.join(self.d, "p", "sess", "subagents")
        os.makedirs(self.sub)

    def _write_stage_logs(self):
        """orch.jsonl (the stage window) and metrics.jsonl (one stage-tagged session row) next to the session dir."""
        self.orch = os.path.join(self.d, "orch.jsonl")
        with open(self.orch, "w", encoding="utf-8") as f:
            for rec in ({"t": 1793091600.0, "ev": "dispatch"}, {"t": 1793098800.0, "ev": "report"}):
                f.write(json.dumps(rec) + "\n")
        self.metrics = os.path.join(self.d, "metrics.jsonl")
        with open(self.metrics, "w", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "ev": "session",
                        "ts": 1793095200.0,
                        "stage": "golden-stage",
                        "task": "task-1",
                        "sid": "agent-1",
                        "agent": "dev",
                        "cost_usd": 0.0,
                        "tools": {"Bash": 2, "Grep": 1, "Read": 1},
                        "search_calls": 3,
                        "lp_calls": 1,
                    }
                )
                + "\n"
            )

    def _write_agent(self):
        records = [
            _usage_record(
                "m1",
                [
                    _tool_use("t1", "Bash", {"command": "lp find retry"}),
                    _tool_use("t2", "Grep", {"pattern": "retry"}),
                    _tool_use("t3", "Bash", {"command": "grep -n retry a.py"}),
                    _tool_use("t4", "Read", {"file_path": "big.py"}),
                ],
            ),
            {"type": "user", "timestamp": "2026-10-27T10:00:01Z", "message": {"content": [_tool_result("t1", "ok"), _tool_result("t4", BIG_RESULT)]}},
            _usage_record("m2", [_tool_use("t5", "Bash", {"command": "lp judge x"})]),
        ]
        with open(os.path.join(self.sub, "agent-1.jsonl"), "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec) + "\n")
        with open(os.path.join(self.sub, "agent-1.meta.json"), "w", encoding="utf-8") as f:
            json.dump({"agentType": "dev", "description": "task-1 golden"}, f)

    def test_main_prints_pinned_output(self):
        self._write_agent()
        self._write_stage_logs()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rn.main([self.d, rn.READ_ONLY_FLAG, "--orch", self.orch])
        printed = out.getvalue()
        self.assertEqual(printed, GOLDEN)

    def test_main_takes_dev_sessions_from_metrics_without_transcripts(self):
        self._write_stage_logs()
        with open(self.metrics, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "session", "stage": "golden-stage", "sid": "agent-1", "agent": "dev", "cost_usd": 0.5}) + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rn.main([self.d, rn.READ_ONLY_FLAG, "--orch", self.orch])
        line = next(x for x in out.getvalue().splitlines() if x.startswith("RETRO-ROLE golden-stage dev "))
        self.assertIn("sessions 1, cost $0.50, search 0, lp 0, nav share n/a", line)
        self.assertTrue(line.endswith(", source metrics"), line)


if __name__ == "__main__":
    unittest.main()
