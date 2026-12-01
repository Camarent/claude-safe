"""Provider, lp_calls and fallback in the metrics session lines and the per-provider cost of aggregate."""

import argparse
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import metrics
from pipeline.ctx import Ctx
from pipeline.util import read_jsonl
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


if __name__ == "__main__":
    unittest.main()
