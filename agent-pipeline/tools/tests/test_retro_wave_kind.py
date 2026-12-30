"""wave-cost compares a task only with the tasks of its own kind (the sorted set of its model sessions' (agent, model) pairs); a kind with fewer than WAVE_MIN tasks gives no signal."""

import json
import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from retro.retro_waves import metrics_signals, wave_breakdown
from tests.support.tmpdirs import tracked_mkdtemp


def _write(records):
    """records: session dicts -> metrics.jsonl path."""
    p = os.path.join(tracked_mkdtemp(), "metrics.jsonl")
    with open(p, "w") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    return p


def _metrics(rows):
    """rows: (task, agent, cost_usd) or (task, agent, cost_usd, model) per session -> metrics.jsonl path."""
    recs = []
    for row in rows:
        t, agent, c = row[:3]
        model = row[3] if len(row) > 3 else "haiku"
        recs.append({"ev": "session", "task": t, "agent": agent, "model": model, "cost_usd": c, "tools": {"Read": 1}})
    return _write(recs)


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
        self.assertIn("dev/haiku", sig[0][1])

    def test_sonnet_review_is_not_compared_with_haiku_reviews(self):
        # C2: one review task on sonnet, far above three haiku review tasks: its kind is (reviewer, sonnet) alone, no signal
        rows = [("r1", "reviewer", 0.5, "haiku"), ("r2", "reviewer", 0.5, "haiku"), ("r3", "reviewer", 0.5, "haiku")]
        rows += [("r4", "reviewer", 2.0, "sonnet")]
        self.assertEqual(metrics_signals(_metrics(rows)), [])

    def test_signal_names_agent_and_model_of_the_kind(self):
        # the kind in the signal text carries both agent and model
        rows = [("r1", "reviewer", 0.5, "haiku"), ("r2", "reviewer", 0.5, "haiku"), ("r3", "reviewer", 0.5, "haiku")]
        rows += [("r4", "reviewer", 2.0, "haiku")]
        sig = metrics_signals(_metrics(rows))
        self.assertEqual([n for n, _ in sig], ["wave-cost"])
        self.assertIn("of kind reviewer/haiku", sig[0][1])

    def test_same_wave_number_in_two_driver_runs_stays_separate(self):
        # C3: two driver runs both use wave 1 for different tasks: tasks are grouped by task, never by wave
        recs = [
            {"ev": "session", "task": "run1-t1", "wave": 1, "agent": "dev", "model": "haiku", "cost_usd": 0.3, "tools": {"Read": 1}},
            {"ev": "session", "task": "run2-t9", "wave": 1, "agent": "dev", "model": "haiku", "cost_usd": 0.3, "tools": {"Read": 1}},
        ]
        p = _write(recs)
        lines = wave_breakdown(p)
        self.assertIn("-- task run1-t1: 1 session(s), $0.30, 0 with no tool data", lines)
        self.assertIn("-- task run2-t9: 1 session(s), $0.30, 0 with no tool data", lines)
        self.assertEqual(sum(1 for line in lines if line.startswith("-- task ")), 2)
        self.assertEqual(metrics_signals(p), [])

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

    def test_stage_level_sessions_without_a_task_are_no_attribution_fault(self):
        rows = [("", agent, 0.5) for agent in ("architect", "arch-auditor", "sec-auditor", "ops", "merger")]
        self.assertEqual(metrics_signals(_metrics(rows)), [])
        self.assertEqual([n for n, _ in metrics_signals(_metrics([*rows, ("", "dev", 0.5)]))], ["untasked-cost"])
        self.assertEqual([n for n, _ in metrics_signals(_metrics([*rows, ("", "pl-reviewer", 0.5)]))], ["untasked-cost"])


if __name__ == "__main__":
    unittest.main()
