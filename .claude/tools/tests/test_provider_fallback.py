"""e1.provider_for: the route a role at a tier runs on, the claude row while an E1 Sonnet event holds, and the router's vibe rows otherwise."""

import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import e1, providers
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


if __name__ == "__main__":
    unittest.main()
