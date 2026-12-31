"""The costliest causes of a stage: what each source of the logs counts, the ranking, the limit, and the numbers file that names them."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import METRICS_LOG, ORCH_LOG, RETRO_STOP_MAX_MIN, SLOW_SUITE_FILE
from retro import retro_numbers
from retro.top_costs import top_cost_signals


class TopCostsTest(unittest.TestCase):
    def setUp(self):
        self.stage = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def _log(self, name, *rows):
        path = self.stage / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def _signals(self):
        return [text for _, text in top_cost_signals(str(self.stage))]

    def test_fixer_runs_on_one_ask_add_up(self):
        run = {"ev": "fixer_run", "ask_ids": ["pr-ready"], "start": 0.0, "end": 600.0, "cost_usd": 0.75}
        self._log(METRICS_LOG, run, {**run, "cost_usd": None})
        self.assertEqual(self._signals(), ["pr-ready: 0.75 USD, 20 min (2x fixer run)"])

    def test_a_stop_counts_until_the_next_event_and_a_night_only_to_the_limit(self):
        self._log(ORCH_LOG, {"ev": "ask", "message": "task-1: red", "t": 0.0}, {"ev": "retry", "task": "task-1", "t": 1800.0})
        self.assertEqual(self._signals(), ["task-1: 0.00 USD, 30 min (1x stop)"])
        self._log(ORCH_LOG, {"ev": "ask", "message": "task-1: red", "t": 0.0}, {"ev": "retry", "task": "task-1", "t": 36000.0})
        self.assertEqual(self._signals(), [f"task-1: 0.00 USD, {RETRO_STOP_MAX_MIN} min (1x stop)"])

    def test_sessions_after_the_first_of_two_red_results_count_as_rework(self):
        reds = [{"ev": "report", "task": "task-1", "verdict": v, "t": t} for v, t in (("FAIL", 10.0), ("BLOCKED", 30.0))]
        sessions = [{"ev": "session", "task": "task-1", "ts": ts, "cost_usd": 2.0, "seconds": 60} for ts in (5.0, 20.0, 40.0)]
        self._log(METRICS_LOG, *sessions, {**sessions[2], "task": "task-2"})
        self._log(ORCH_LOG, *reds)
        self.assertEqual(self._signals(), ["task-1: 4.00 USD, 2 min (2x session after a red result)"])
        self._log(ORCH_LOG, reds[0])
        self.assertEqual(self._signals(), [])

    def test_a_fixer_run_and_its_stop_are_one_item_and_their_time_counts_once(self):
        self._log(METRICS_LOG, {"ev": "fixer_run", "ask_ids": ["task-1"], "start": 0.0, "end": 1200.0, "cost_usd": 2.0})
        self._log(ORCH_LOG, {"ev": "ask", "message": "task-1: red", "t": 0.0}, {"ev": "retry", "task": "task-1", "t": 1500.0})
        self.assertEqual(self._signals(), ["task-1: 2.00 USD, 25 min (1x fixer run, 1x stop)"])

    def test_the_three_costliest_are_named_and_a_cheap_cause_is_not(self):
        rows = [{"kind": "slow-pass", "step": f"task-{n}", "seconds": n * 900.0} for n in range(1, 6)]
        self._log(f"retro/{SLOW_SUITE_FILE}", *rows)
        self.assertEqual([t.split(":")[0] for t in self._signals()], [f"task-{n}" for n in (5, 4, 3)])
        self._log(f"retro/{SLOW_SUITE_FILE}", {**rows[0], "seconds": 60.0})
        self.assertEqual(self._signals(), [])

    def test_the_numbers_file_names_them_first(self):
        self._log(f"retro/{SLOW_SUITE_FILE}", {"kind": "slow-suite", "step": "final-test", "seconds": 3600.0})
        self._log(ORCH_LOG, {"ev": "dispatch", "id": "a1", "t": 1.0})
        logs = self.stage / "logs"
        logs.mkdir()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            retro_numbers.main([str(logs), "--orch", str(self.stage / ORCH_LOG)])
        self.assertEqual(out.getvalue().splitlines()[0], "RETRO top-cost: final-test: 0.00 USD, 60 min (1x slow command)")


if __name__ == "__main__":
    unittest.main()
