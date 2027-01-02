"""providers.route: the provider settings, the config errors and the PROVIDER_ROUTES rows."""

import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import providers
from pipeline.configuration import PROVIDER_ROUTES, VIBE_TIME_CAP_S


class RouterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CS_PROVIDERS", None)
        cwd = mock.patch("os.getcwd", return_value=tmp.name)
        cwd.start()
        self.addCleanup(cwd.stop)

    def _settings(self, **values):
        """Patch what the router reads: the setting PROVIDERS and the constants named in VALUES; the rest keep their values."""
        patches = [mock.patch.object(providers, name, value) for name, value in values.items() if name != "PROVIDERS"]
        if "PROVIDERS" in values:
            patches.append(mock.patch.object(providers, "tool_setting", return_value=values["PROVIDERS"]))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_unknown_role_is_claude(self):
        self._settings(PROVIDERS=("claude", "vibe"))
        row = providers.route("no-such-role", None)
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["role"], "no-such-role")

    def test_provider_not_enabled_is_claude(self):
        self._settings(PROVIDERS=("claude",))  # Mistral switched off (CS_PROVIDERS=claude)
        row = providers.route("dev", 2)
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["model"], "")

    def test_default_enables_mistral_for_the_routed_roles(self):
        row = providers.route("dev", 2)  # default PROVIDERS: claude and vibe (owner decision 2026-12-01); only the routed session calls the router
        self.assertEqual(row["provider"], "vibe")
        self.assertEqual(row["model"], "mistral-large-4-0")

    def test_enabled_provider_returns_the_route_row(self):
        self._settings(PROVIDERS=("claude", "vibe"))
        row = providers.route("dev", 2)
        self.assertEqual(row["provider"], "vibe")
        self.assertEqual(row["model"], "mistral-large-4-0")
        self.assertEqual(row["max_turns"], 120)

    def test_unknown_provider_in_routes_raises(self):
        rows = (("dev", 2, "no-such-provider", "m", "medium", 40, 0.5, 900),)
        self._settings(PROVIDER_ROUTES=rows)
        with self.assertRaises(providers.ProviderConfigError):
            providers.route("dev", 2)

    def test_unknown_provider_in_fallback_raises(self):
        self._settings(PROVIDER_FALLBACK=(("vibe", "no-such-provider"),))
        with self.assertRaises(providers.ProviderConfigError):
            providers.route("dev", 2)

    def test_unknown_provider_in_enabled_list_raises(self):
        self._settings(PROVIDERS=("claude", "no-such-provider"))
        with self.assertRaises(providers.ProviderConfigError):
            providers.route("dev", 2)

    def test_routed_roles_default_to_vibe_and_the_others_to_claude(self):
        for row in PROVIDER_ROUTES:
            route = dict(zip(providers.ROUTE_FIELDS, row, strict=True))
            self.assertEqual(providers.route(route["role"], route["tier"])["provider"], "vibe", route["role"])
        for role in ("reviewer", "auditor", "architect"):
            self.assertEqual(providers.route(role, None)["provider"], "claude", role)

    def test_fallback_provider(self):
        self.assertEqual(providers.fallback_provider("vibe"), "claude")
        self.assertEqual(providers.fallback_provider("claude"), "vibe")  # a Claude usage limit reruns the routed role on Mistral
        self._settings(PROVIDER_FALLBACK=(("vibe", "claude"),))
        self.assertEqual(providers.fallback_provider("vibe"), "claude")
        self.assertEqual(providers.fallback_provider("claude"), "claude")  # no row: back to claude


class RouteRowsTest(unittest.TestCase):
    def test_the_four_trial_roles_are_routed(self):
        routed = {(row[0], row[1]) for row in PROVIDER_ROUTES}
        for key in (("dev", 2), ("final-docs", None), ("plan-reviewer", None), ("fix-plan", None)):
            self.assertIn(key, routed)

    def test_final_docs_route_allows_seventy_turns_within_the_time_cap(self):
        final_docs = next(row for row in PROVIDER_ROUTES if row[0] == "final-docs")
        max_turns, time_limit = final_docs[5], final_docs[6]  # the max_turns and time_limit positions of ROUTE_FIELDS
        self.assertGreaterEqual(max_turns, 70)
        self.assertLess(time_limit, VIBE_TIME_CAP_S)

    def test_plan_fix_copies_fix_plan(self):
        rows = {r[0]: r[2:] for r in PROVIDER_ROUTES}
        self.assertEqual(rows["plan-fix"], rows["fix-plan"])


if __name__ == "__main__":
    unittest.main()
