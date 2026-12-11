"""Provider, lp_calls and fallback in the metrics session lines and the per-provider cost of aggregate."""

import argparse
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import metrics
from pipeline.configuration import METRICS_LOG, ORCH_LOG, WORK_DIR
from pipeline.ctx import Ctx
from pipeline.util import read_jsonl
from retro import agent_cost, feature_retro
from tests.support.tmpdirs import tracked_mkdtemp


def usage(cost=0.5, **extra):
    from pipeline.claude import SUMS

    u = dict.fromkeys(SUMS, 1) | {"cost_usd": cost, "error": False, "sid": "sess-1"}
    return u | extra


class ProviderMetricsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "s"))
        self.c = Ctx(argparse.Namespace(stage="s", dir=self.d))

    def lines(self):
        return read_jsonl(self.c.metrics)

    def test_vibe_row_carries_provider_vibe_and_the_mistral_model(self):
        rec = metrics.session_line(self.c, "a1", "dev", "devstral", usage(provider="vibe"))
        self.assertEqual((rec["provider"], rec["model"]), ("vibe", "devstral"))
        self.assertEqual(self.lines()[0]["provider"], "vibe")

    def test_claude_row_carries_provider_claude(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(provider="claude"))
        self.assertEqual(rec["provider"], "claude")

    def test_usage_without_provider_reads_as_claude(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        self.assertEqual(rec["provider"], "claude")

    def test_lp_calls_and_fallback_are_stored_only_when_set(self):
        plain = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        self.assertNotIn("lp_calls", plain)
        self.assertNotIn("fallback", plain)
        rec = metrics.session_line(self.c, "a2", "dev", "devstral", usage(provider="vibe", lp_calls=3, fallback="usage-limit"))
        self.assertEqual((rec["lp_calls"], rec["fallback"]), (3, "usage-limit"))
        self.assertIsInstance(rec["lp_calls"], int)

    def test_aggregate_totals_cost_per_provider_and_in_all(self):
        metrics.session_line(self.c, "a1", "dev", "devstral", usage(0.25, provider="vibe"))
        metrics.session_line(self.c, "a2", "dev", "devstral", usage(0.5, provider="vibe"))
        metrics.session_line(self.c, "a3", "dev", "devstral", usage(1.0, provider="claude"))
        agg = metrics.aggregate(self.lines())[("devstral", "dev")]
        self.assertEqual(agg["cost_usd"], 1.75)
        self.assertEqual(agg["by_provider"], {"vibe": 0.75, "claude": 1.0})

    def test_aggregate_reads_old_rows_without_provider_as_claude(self):
        from pipeline.claude import SUMS

        old = dict.fromkeys(SUMS, 1) | {"ev": "session", "model": "haiku", "agent": "dev", "cost_usd": 0.5}
        agg = metrics.aggregate([old])[("haiku", "dev")]
        self.assertEqual(agg["by_provider"], {"claude": 0.5})


def session(provider, agent, model, cost, **extra):
    """A metrics session line as read back from metrics.jsonl (token fields left at 0)."""
    return {"ev": "session", "provider": provider, "agent": agent, "model": model, "cost_usd": cost} | extra


class MixedRunDigestTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            session("claude", "dev", "haiku", 1.0),
            session("vibe", "dev", "devstral", 0.25, lp_calls=3),
            session("vibe", "dev", "devstral", 0.5),
            {"ev": "wave", "sessions": 3},
        ]

    def test_claude_and_vibe_rows_are_separate_groups(self):
        groups = agent_cost._metric_groups(self.rows)
        self.assertEqual(set(groups), {("claude", "haiku", "dev"), ("vibe", "devstral", "dev")})
        self.assertEqual(groups[("vibe", "devstral", "dev")]["n"], 2)

    def test_provider_without_field_reads_as_claude_in_groups(self):
        groups = agent_cost._metric_groups([session(None, "dev", "haiku", 1.0)])
        self.assertIn(("claude", "haiku", "dev"), groups)

    def test_report_shows_provider_next_to_model(self):
        text = agent_cost.metrics_report(self.rows, "m.jsonl")
        self.assertIn("provider", text.splitlines()[1])
        self.assertIn("vibe     devstral", text)
        self.assertIn("claude   haiku", text)

    def test_per_provider_split_adds_up_to_total(self):
        split = agent_cost._provider_split(self.rows)
        self.assertEqual({p: (s["n"], s["rec"]) for p, s in split.items()}, {"claude": (1, 1.0), "vibe": (2, 0.75)})
        self.assertEqual(sum(s["rec"] for s in split.values()), 1.75)
        text = agent_cost.metrics_report(self.rows, "m.jsonl")
        self.assertIn("per provider (recorded): claude 1 sessions $1.00, lp calls 0; vibe 2 sessions $0.75, lp calls 3", text)
        self.assertIn("total recorded $1.75", text)

    def test_lp_calls_per_provider_read_from_digest(self):
        self.assertEqual(agent_cost._provider_split(self.rows)["vibe"]["lp"], 3)
        self.assertEqual(agent_cost._provider_split(self.rows)["claude"]["lp"], 0)


class FeatureRetroFallbackTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.feature = os.path.join(self.d, WORK_DIR, "F")
        self.phase = os.path.join(self.feature, "phases", "p1")
        os.makedirs(self.phase)

    def write_metrics(self, rows):
        with open(os.path.join(self.phase, METRICS_LOG), "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in rows) + "\n")

    def test_fallback_line_counts_sessions_and_roles(self):
        self.write_metrics(
            [
                session("claude", "dev", "haiku", 1.0),
                session("claude", "reviewer", "haiku", 1.0, fallback="usage-limit"),
                session("vibe", "dev", "devstral", 0.5, fallback="vibe-failed"),
            ]
        )
        self.assertEqual(feature_retro.fallback_lines(self.feature, self.d), ["provider fallback ran: 2 sessions, roles dev,reviewer"])

    def test_no_fallback_line_when_none_ran(self):
        self.write_metrics([session("claude", "dev", "haiku", 1.0)])
        self.assertEqual(feature_retro.fallback_lines(self.feature, self.d), [])
        self.assertNotIn("provider fallback", feature_retro.render("F", {}, (), feature_retro.fallback_lines(self.feature, self.d)))


class VibeFailureMetricsTest(unittest.TestCase):
    def test_claude_row_that_reran_a_failed_vibe_run_carries_the_cause(self):
        from pipeline import metrics

        rec: dict = {}
        metrics._add_session_fields(
            rec, {"vibe_failed_cost": 0.5, "vibe_failure_kind": "cap_timeout", "vibe_failure_error": "vibe timed out", "vibe_failure_seconds": 900.2}
        )
        self.assertEqual((rec["vibe_failure_kind"], rec["vibe_failure_error"], rec["vibe_failure_seconds"]), ("cap_timeout", "vibe timed out", 900.2))

    def test_claude_row_keeps_every_refused_call_in_full_from_the_blocked_log(self):
        from pipeline import metrics, vibe_confine
        from pipeline.configuration import SESS_VIBE_REFUSED

        state = tracked_mkdtemp(prefix="state-")
        long_command = "cat " + "x" * 600
        with open(os.path.join(state, vibe_confine.BLOCKED_LOG), "w", encoding="utf-8") as f:
            for i in range(5):
                f.write(json.dumps({"tool": "file_system.bash", "command": f"{long_command}{i}", "why": "w" * 500}) + "\n")
        rec: dict = {}
        metrics._add_session_fields(
            rec,
            {"vibe_failed_cost": 0.5, "vibe_failure_kind": "blocked", "vibe_failure_error": "BLOCKED", "vibe_refused": vibe_confine.refused_calls(state)},
        )
        self.assertEqual(len(rec[SESS_VIBE_REFUSED]), 5)
        self.assertEqual(rec[SESS_VIBE_REFUSED][4]["command"], f"{long_command}4")
        self.assertEqual(rec[SESS_VIBE_REFUSED][4]["why"], "w" * 500)

    def test_vibe_row_carries_cap_stop_and_denial_count_and_claude_row_does_not(self):
        from pipeline import metrics

        rec: dict = {}
        metrics._add_session_fields(rec, {"provider": "vibe", "cap_s": 1800, "stopped": "time_limit", "denial_count": 7})
        self.assertEqual((rec["vibe_cap_s"], rec["vibe_stopped"], rec["denial_count"]), (1800.0, "time_limit", 7))
        rec = {}
        metrics._add_session_fields(rec, {"provider": "claude", "cap_s": 1800, "denial_count": 7})
        self.assertEqual(rec, {})

    def test_retro_names_the_failure_causes(self):
        d = tracked_mkdtemp()
        phase = os.path.join(d, WORK_DIR, "F", "phases", "p1")
        os.makedirs(phase)
        with open(os.path.join(phase, ORCH_LOG), "w", encoding="utf-8") as f:
            for k in ("cap_timeout", "cap_timeout", "config"):
                f.write(json.dumps({"ev": "provider_fallback", "provider": "vibe", "kind": k}) + "\n")
        lines = feature_retro.fallback_lines(os.path.join(d, WORK_DIR, "F"), d)
        self.assertIn("provider fallback causes: cap_timeout 2, config 1", lines)


if __name__ == "__main__":
    unittest.main()
