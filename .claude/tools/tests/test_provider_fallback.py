"""e1.provider_for: the route a role at a tier runs on, the claude row while an E1 Sonnet event holds, and the router's vibe rows otherwise."""

import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, e1, provider_vibe, providers
from pipeline.configuration import (
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    HAIKU_DEV_TRIES,
    MODEL_HAIKU,
    MODEL_SONNET,
    literals,
)

TODAY = datetime.date(2026, 12, 1)


def dispatch(sid, role, model=MODEL_HAIKU, why=None):
    """Synthetic dispatch event of step SID."""
    return {"ev": EV_DISPATCH, "id": sid, "role": role, "model": model, "why": why}


def report(sid, role, verdict, file=""):
    """Synthetic report event of step SID."""
    return {"ev": EV_REPORT, "id": sid, "role": role, "verdict": verdict, "file": file}


def red_test_run(sid):
    """One red test run: its script dispatch then its FAIL report."""
    return [dispatch(sid, "script", why="test run: Test lines"), report(sid, "script", FAIL)]


class ProviderForTest(unittest.TestCase):
    def setUp(self):
        self._settings(PROVIDERS=("claude", "vibe"))

    def _settings(self, **values):
        """-> patch the settings the router reads: `values` win, the rest keep their defaults."""

        def fake(name):
            return values[name] if name in values else literals._SETTINGS[name][0]

        patch = mock.patch.object(providers, "tool_setting", side_effect=fake)
        patch.start()
        self.addCleanup(patch.stop)

    def test_haiku_dev_takes_the_router_row(self):
        row = e1.provider_for("dev", 2, [], TODAY)
        self.assertEqual(row, providers.route("dev", 2, TODAY))
        self.assertEqual(row["provider"], "vibe")

    def test_sonnet_e1_dev_keeps_the_claude_row(self):
        mine = [dispatch(1, "dev")]
        for sid in range(2, 2 + HAIKU_DEV_TRIES):
            mine += red_test_run(sid)
        self.assertEqual(e1.model_for("dev", None, mine)[0], MODEL_SONNET)
        row = e1.provider_for("dev", 2, mine, TODAY)
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["model"], "")

    def test_sonnet_e1_escalate_keeps_the_claude_row(self):
        mine = [dispatch(1, "dev"), report(1, "dev", ESCALATE)]
        self.assertEqual(e1.provider_for("dev", 2, mine, TODAY)["provider"], "claude")

    def test_role_outside_provider_routes_stays_claude(self):
        self.assertEqual(e1.provider_for("reviewer", None, [], TODAY)["provider"], "claude")

    def test_router_decides_when_no_e1_event(self):
        self._settings(PROVIDERS=("claude",))
        self.assertEqual(e1.provider_for("dev", 2, [], TODAY)["provider"], "claude")
        self.assertEqual(e1.provider_for("dev", 2, [], TODAY), providers.route("dev", 2, TODAY))


CLAUDE_ROW = ("dev", 2, "claude", "", "", None, None, None)
VIBE_ROW = ("dev", 2, "vibe", literals.MISTRAL_LARGE, "medium", 40, 0.50, 900)
SESSION_ARGS = ["-p", "--model", MODEL_HAIKU, "--", "PROMPT"]
LIMIT = {"is_error": True, "result": "You've hit your 5-hour limit · resets in 2 hours"}
DONE = {"is_error": False, "result": "done", "num_turns": 3}


def patch_settings(case, **values):
    """-> patch the settings the router reads for the test CASE: `values` win, the rest keep their defaults."""

    def fake(name):
        return values[name] if name in values else literals._SETTINGS[name][0]

    patch = mock.patch.object(providers, "tool_setting", side_effect=fake)
    patch.start()
    case.addCleanup(patch.stop)


def vibe_usage(clean=False, error="", stopped=""):
    """A usage dict as provider_vibe.run returns it, with the given failure."""
    return {"provider": "vibe", "model": literals.MISTRAL_LARGE, "clean_failure": clean, "error": error, "stopped": stopped}


class Clock:
    """A fake wait clock: sleep advances now."""

    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class SessionRouteTest(unittest.TestCase):
    def setUp(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(CLAUDE_ROW, VIBE_ROW), PROVIDER_FALLBACK=(("claude", "vibe"),))
        self.clock = Clock()
        self.sleep = mock.Mock(side_effect=self.clock.advance)

    def claude_runs(self, *results):
        patch = mock.patch.object(claude, "run_claude", side_effect=list(results))
        mocked = patch.start()
        self.addCleanup(patch.stop)
        return mocked

    def vibe_runs(self, result):
        patch = mock.patch.object(provider_vibe, "run", return_value=result)
        mocked = patch.start()
        self.addCleanup(patch.stop)
        return mocked

    def session(self, **kw):
        return claude.session(SESSION_ARGS, "/work", 60, sleep=self.sleep, now=self.clock.now, **kw)

    def test_no_role_runs_the_claude_path_with_its_provider_and_model(self):
        self.claude_runs(DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session()
        self.assertEqual((res["provider"], res["model"]), ("claude", MODEL_HAIKU))
        vibe.assert_not_called()

    def test_vibe_route_runs_provider_vibe_and_returns_its_usage(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session(role="dev", tier=2)
        self.assertEqual(res, vibe_usage())
        self.assertEqual(vibe.call_args.args[0]["provider"], "vibe")
        self.assertEqual(vibe.call_args.args[1], "PROMPT")
        claude_run.assert_not_called()

    def test_usage_limit_reruns_once_on_vibe_without_sleep(self):
        self._claude_route_with_vibe_row()
        claude_run = self.claude_runs(LIMIT, DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session(role="dev", tier=2)
        self.sleep.assert_not_called()
        self.assertEqual(claude_run.call_count, 1)
        vibe.assert_called_once()
        self.assertEqual(res["fallback"], "usage-limit")
        self.assertEqual(res["provider"], "vibe")

    def test_usage_limit_without_fallback_route_keeps_the_wait(self):
        self._claude_route_with_vibe_row(with_vibe_row=False)
        claude_run = self.claude_runs(LIMIT, DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session(role="dev", tier=2)
        self.sleep.assert_called()
        self.assertEqual(claude_run.call_count, 2)
        vibe.assert_not_called()
        self.assertNotIn("fallback", res)
        self.assertEqual(res["provider"], "claude")

    def test_vibe_clean_failure_reruns_once_on_claude(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        self.vibe_runs(vibe_usage(clean=True, error="vibe rc=1"))
        res = self.session(role="dev", tier=2)
        claude_run.assert_called_once()
        self.assertEqual(res["fallback"], "vibe-failed")
        self.assertEqual(res["provider"], "claude")

    def test_vibe_time_limit_does_not_rerun(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        self.vibe_runs(vibe_usage(stopped="time_limit"))
        res = self.session(role="dev", tier=2)
        claude_run.assert_not_called()
        self.assertNotIn("fallback", res)

    def test_vibe_diff_blocked_does_not_rerun(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        self.vibe_runs(vibe_usage(error="BLOCKED: src/x.py"))
        res = self.session(role="dev", tier=2)
        claude_run.assert_not_called()
        self.assertNotIn("fallback", res)

    def _claude_route_with_vibe_row(self, with_vibe_row=True):
        """The dev row at tier 2 runs on claude; the vibe row stays for the usage-limit fallback when with_vibe_row."""
        routes = (CLAUDE_ROW, VIBE_ROW) if with_vibe_row else (CLAUDE_ROW,)
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=routes, PROVIDER_FALLBACK=(("claude", "vibe"),))


if __name__ == "__main__":
    unittest.main()
