"""providers.route: the provider settings, the config errors and the routes seeded from docs/trials/mistral-routing.md."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.abspath(os.path.join(TOOLS, "..", ".."))
sys.path.insert(0, TOOLS)

from pipeline import providers
from pipeline.configuration import literals

TRIAL_DOC = os.path.join(ROOT, "docs", "trials", "mistral-routing.md")
PROVIDER_KEYS = (
    "PROVIDERS",
    "PROVIDER_FALLBACK",
    "PROVIDER_ROUTES",
    "PROVIDER_PRICES",
    "VIBE_CMD",
    "VIBE_BACKOFF_S",
    "VIBE_RETRIES",
    "VIBE_MAX_PARALLEL",
    "VIBE_TOOL_MAP",
)
# the trial table's role names that differ from the route role: plan-fix copies the fix-plan row
TRIAL_ROLE_OF = {"plan-fix": "fix-plan"}


class RouterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in PROVIDER_KEYS:
            os.environ.pop(literals.TOOL_ENV_PREFIX + name, None)
        settings = mock.patch.dict(literals._SETTINGS)  # enable_production_providers changes the PROVIDERS default in this process: undo it after each test
        settings.start()
        self.addCleanup(settings.stop)
        cwd = mock.patch("os.getcwd", return_value=tmp.name)
        cwd.start()
        self.addCleanup(cwd.stop)

    def _settings(self, **values):
        """-> patch the settings the router reads: `values` win, the rest keep their defaults."""

        def fake(name):
            return values[name] if name in values else literals._SETTINGS[name][0]

        patch = mock.patch.object(providers, "tool_setting", side_effect=fake)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_provider_key_is_a_setting(self):
        for name in PROVIDER_KEYS:
            self.assertIn(name, literals._SETTINGS)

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

    def test_library_default_is_claude_only_so_no_test_can_start_a_real_model_call(self):
        self.assertEqual(providers.route("dev", 2)["provider"], "claude")

    def test_the_entry_points_enable_mistral_for_the_routed_roles(self):
        literals.enable_production_providers()  # what wave.py and plan.py call (owner decision 2026-12-01: Mistral Large 4 runs the routed roles)
        row = providers.route("dev", 2)
        self.assertEqual(row["provider"], "vibe")
        self.assertEqual(row["model"], "mistral-large-4-0")

    def test_the_entry_point_does_not_touch_the_environment_so_children_stay_claude_only(self):
        # the first version set CS_PROVIDERS in os.environ: every child (dev session, qrun, the tests a dev runs) inherited it and started real vibe calls
        literals.enable_production_providers()
        self.assertNotIn(literals.TOOL_ENV_PREFIX + "PROVIDERS", os.environ)

    def test_a_child_process_of_a_real_run_sees_claude_only(self):
        literals.enable_production_providers()
        probe = f"import sys; sys.path.insert(0, {TOOLS!r}); from pipeline.configuration import tool_setting; print(','.join(tool_setting('PROVIDERS')))"
        out = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, check=True, env=dict(os.environ), cwd=tempfile.gettempdir())
        self.assertEqual(out.stdout.strip(), "claude")

    def test_a_callers_own_providers_setting_wins_over_the_entry_point(self):
        os.environ[literals.TOOL_ENV_PREFIX + "PROVIDERS"] = "claude"  # CS_PROVIDERS=claude turns Mistral off
        literals.enable_production_providers()
        self.assertEqual(providers.route("dev", 2)["provider"], "claude")

    def test_the_entry_points_call_enable_production_providers(self):
        tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("wave.py", "plan.py"):
            with open(os.path.join(tools, name), encoding="utf-8") as f:
                self.assertIn("enable_production_providers()", f.read(), name)

    def test_enabled_provider_returns_the_route_row(self):
        self._settings(PROVIDERS=("claude", "vibe"))
        row = providers.route("dev", 2)
        self.assertEqual(row["provider"], "vibe")
        self.assertEqual(row["model"], "mistral-large-4-0")
        self.assertEqual(row["max_turns"], 60)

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

    def test_routed_roles_run_on_vibe_in_production_and_the_others_on_claude(self):
        literals.enable_production_providers()
        for row in literals.PROVIDER_ROUTES:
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

    def test_env_overrides_parse(self):
        os.environ[literals.TOOL_ENV_PREFIX + "PROVIDERS"] = "claude, vibe"
        self.assertEqual(literals.tool_setting("PROVIDERS"), ("claude", "vibe"))
        os.environ[literals.TOOL_ENV_PREFIX + "VIBE_RETRIES"] = "3"
        self.assertEqual(literals.tool_setting("VIBE_RETRIES"), 3)


def _trial_rows():
    """-> the trial table rows keyed by (role, tier), each as a dict of the route fields (n/a tier = None)."""
    rows = {}
    with open(TRIAL_DOC, encoding="utf-8") as f:
        for line in f:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 7 or cells[0] == "role" or cells[0].startswith("---"):
                continue
            if cells[0] == "usage-limit fallback":  # the fallback row: PROVIDER_FALLBACK, not a route
                continue
            tier = None if cells[1] == "n/a" else int(cells[1])
            rows[(cells[0], tier)] = {
                "model": cells[2],
                "reasoning": cells[3],
                "max_turns": int(cells[4]),
                "max_price": float(cells[5]),
                "time_limit": int(cells[6]),
            }
    return rows


class TrialSeedTest(unittest.TestCase):
    def test_routes_match_trial_table(self):
        trial = _trial_rows()
        for row in literals.PROVIDER_ROUTES:
            route = dict(zip(providers.ROUTE_FIELDS, row, strict=True))
            role = str(route["role"])
            key = (TRIAL_ROLE_OF.get(role, role), route["tier"])
            self.assertIn(key, trial, f"route row {route['role']} tier {route['tier']} has no trial row")
            want = trial[key]
            self.assertEqual(
                (route["model"], route["reasoning"], route["max_turns"], route["max_price"], route["time_limit"]),
                (want["model"], want["reasoning"], want["max_turns"], want["max_price"], want["time_limit"]),
                route["role"],
            )

    def test_the_four_trial_roles_are_routed(self):
        routed = {(row[0], row[1]) for row in literals.PROVIDER_ROUTES}
        for key in (("dev", 2), ("final-docs", None), ("plan-reviewer", None), ("fix-plan", None)):
            self.assertIn(key, routed)

    def test_plan_fix_copies_fix_plan(self):
        rows = {r[0]: r[2:] for r in literals.PROVIDER_ROUTES}
        self.assertEqual(rows["plan-fix"], rows["fix-plan"])


if __name__ == "__main__":
    unittest.main()
