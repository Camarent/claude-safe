"""wave-cost compares a task only with the tasks of its own kind (the sorted set of its model sessions' agents); a kind with fewer than WAVE_MIN tasks gives no signal."""

import json
import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from retro.retro_waves import metrics_signals
from tests.support.tmpdirs import tracked_mkdtemp


def _metrics(rows):
    """rows: (task, agent, cost_usd) per session -> metrics.jsonl path."""
    p = os.path.join(tracked_mkdtemp(), "metrics.jsonl")
    with open(p, "w") as f:
        for t, agent, c in rows:
            f.write(json.dumps({"ev": "session", "task": t, "agent": agent, "cost_usd": c, "tools": {"Read": 1}}) + "\n")
    return p


class WaveKindTest(unittest.TestCase):
    def test_audit_wave_is_not_compared_with_cheap_dev_waves(self):
        # C1: three cheap dev waves and one audit wave of three auditors: the audit wave is its own kind
        rows = [("d1", "dev", 0.30), ("d2", "dev", 0.30), ("d3", "dev", 0.30)]
        rows += [("a1", "auditor", 0.9), ("a1", "auditor", 0.9), ("a1", "auditor", 0.9)]
        self.assertEqual(metrics_signals(_metrics(rows)), [])

    def test_one_dev_wave_far_above_its_kind_still_signals(self):
        # C2: one dev task far above three other dev tasks
        rows = [("d1", "dev", 0.5), ("d2", "dev", 0.5), ("d3", "dev", 0.5), ("d4", "dev", 2.0)]
        sig = metrics_signals(_metrics(rows))
        self.assertEqual([n for n, _ in sig], ["wave-cost"])
        self.assertIn("task d4", sig[0][1])

    def test_each_kind_has_its_own_median(self):
        # C4: dev median $0.30, auditor median $0.90; neither wave is above 2x its own kind
        rows = [("d1", "dev", 0.30), ("d2", "dev", 0.30), ("d3", "dev", 0.30)]
        rows += [("a1", "auditor", 0.9), ("a2", "auditor", 0.9), ("a3", "auditor", 0.9)]
        self.assertEqual(metrics_signals(_metrics(rows)), [])

    def test_kind_with_fewer_than_min_waves_gives_no_signal(self):
        # a kind of two waves, however expensive, is not judged
        rows = [("d1", "dev", 0.3), ("d2", "dev", 0.3), ("d3", "dev", 0.3)]
        rows += [("a1", "auditor", 5.0), ("a2", "auditor", 0.01)]
        self.assertEqual(metrics_signals(_metrics(rows)), [])

    def test_untasked_model_cost_is_named_not_dropped(self):
        # C1: a model session with no task is not compared, but the report names its cost
        rows = [("d1", "dev", 0.3), ("d2", "dev", 0.3), ("", "dev", 0.5)]
        sig = metrics_signals(_metrics(rows))
        self.assertEqual([n for n, _ in sig], ["untasked-cost"])
        self.assertIn("1 model session(s), $0.50", sig[0][1])


if __name__ == "__main__":
    unittest.main()
