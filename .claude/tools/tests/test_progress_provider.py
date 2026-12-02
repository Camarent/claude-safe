"""Sonnet/Opus budget and status line count claude dispatches only; the other provider's calls show on their own."""

import json
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import progress
from pipeline.configuration import MODEL_SONNET, VIBE_PROVIDER
from pipeline.ctx import Ctx
from pipeline.limits import heavy_count
from tests.support.tmpdirs import tracked_mkdtemp

DISPATCHES = [
    {"ev": "dispatch", "id": "a1", "agent": "dev", "model": MODEL_SONNET},
    {"ev": "dispatch", "id": "a2", "agent": "dev", "model": MODEL_SONNET},
    {"ev": "dispatch", "id": "a3", "agent": "dev", "model": MODEL_SONNET},
]
VIBE_SESSION = {"ev": "session", "id": "a2", "provider": VIBE_PROVIDER}


class HeavyCountByProvider(unittest.TestCase):
    def test_dispatch_on_other_provider_is_not_counted(self):
        self.assertEqual(heavy_count(DISPATCHES, [VIBE_SESSION]), 2)  # a2 ran on vibe; a3 has no record yet: counts

    def test_no_metrics_counts_every_heavy_dispatch(self):
        self.assertEqual(heavy_count(DISPATCHES), 3)


class StatusLineByProvider(unittest.TestCase):
    def _stage(self, dispatches, sessions):
        d = tracked_mkdtemp()
        stage = os.path.join(d, ".work", "plain")
        os.makedirs(stage)
        open(os.path.join(stage, "TASKS.md"), "w").close()
        with open(os.path.join(stage, "orch.jsonl"), "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in dispatches))
        with open(os.path.join(stage, "metrics.jsonl"), "w") as f:
            f.write("".join(json.dumps(s) + "\n" for s in sessions))
        return Ctx(SimpleNamespace(stage="plain", dir=d))

    def test_other_provider_calls_print_after_claude_count(self):
        c = self._stage(DISPATCHES, [VIBE_SESSION])
        self.assertEqual(c.disp, 2)
        line = progress.status_line(c, [{"id": "a3", "agent": "dev"}])
        self.assertIn(f"2 Sonnet/Opus calls · 1 {VIBE_PROVIDER} calls · $0.00", line)

    def test_no_other_provider_calls_omit_the_part(self):
        c = self._stage(DISPATCHES, [])
        self.assertIn("3 Sonnet/Opus calls · $0.00", progress.status_line(c, []))
        self.assertNotIn(VIBE_PROVIDER, progress.status_line(c, []))


if __name__ == "__main__":
    unittest.main()
