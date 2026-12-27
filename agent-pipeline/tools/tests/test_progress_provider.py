"""Sonnet/Opus budget and status line count claude dispatches only; the other provider's calls show on their own."""

import contextlib
import io
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import cli_wave, progress
from pipeline.configuration import MODEL_SONNET, VIBE_PROVIDER
from pipeline.ctx import Ctx
from pipeline.limits import heavy_count
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp


def _run_steps(c, wave, steps):
    """One run of cli_wave.run_loop with driver.run_slots standing in: it asks once for the wave, runs `steps(c)` (the steps' writes), and the run ends done."""

    def run_slots(ctx, ask, admit):  # admit is not needed: the limits are not under test here
        ask()
        steps(ctx)
        return {"action": "done", "message": ""}

    a = SimpleNamespace(stage="s", dir=c.dir, max_budget_usd=None)
    decision = {"action": "dispatch", "dispatches": wave}
    with (
        mock.patch.object(cli_wave.driver, "run_slots", side_effect=run_slots),
        mock.patch.object(cli_wave.driver, "orch_inproc", return_value=decision),
        mock.patch.object(cli_wave.metrics, "total_line"),
    ):
        return cli_wave.run_loop(a, c)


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
        self.assertIn(f"planned 2 Sonnet/Opus calls · 1 {VIBE_PROVIDER} calls · $0.00", line)

    def test_no_other_provider_calls_omit_the_part(self):
        c = self._stage(DISPATCHES, [])
        self.assertIn("planned 3 Sonnet/Opus calls · $0.00", progress.status_line(c, []))
        self.assertNotIn(VIBE_PROVIDER, progress.status_line(c, []))

    def test_wave_recount_skips_other_provider_dispatch(self):
        c = self._stage(DISPATCHES, [VIBE_SESSION])
        wave = [{"id": "a4", "agent": "dev", "model": MODEL_SONNET}]

        def run_wave_steps(ctx):  # stands in for the agents: the wave logs dispatch a4 and its vibe session
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a4", "agent": "dev", "model": MODEL_SONNET}) + "\n")
            with open(ctx.metrics, "a") as f:
                f.write(json.dumps({"ev": "session", "id": "a4", "provider": VIBE_PROVIDER}) + "\n")

        with contextlib.redirect_stdout(io.StringIO()):
            _run_steps(c, wave, run_wave_steps)
        self.assertEqual(c.disp, 2)  # a1 and a3 count; a2 and a4 ran on vibe

    def test_wave_raising_still_recounts_from_logs(self):
        c = self._stage(DISPATCHES, [VIBE_SESSION])
        wave = [{"id": "a4", "agent": "dev", "model": MODEL_SONNET}]

        def run_wave_steps(ctx):  # the wave logs dispatch a4 and its vibe session, then fails
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a4", "agent": "dev", "model": MODEL_SONNET}) + "\n")
            with open(ctx.metrics, "a") as f:
                f.write(json.dumps({"ev": "session", "id": "a4", "provider": VIBE_PROVIDER}) + "\n")
            raise RuntimeError("wave failed")

        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            _run_steps(c, wave, run_wave_steps)
        self.assertEqual(c.disp, heavy_count(read_jsonl(c.log), read_jsonl(c.metrics)))  # the logs, not the pre-count of 3
        self.assertEqual(c.disp, 2)  # a1 and a3 count; a2 and a4 ran on vibe


if __name__ == "__main__":
    unittest.main()
