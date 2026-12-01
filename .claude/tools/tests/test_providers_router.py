"""providers.route: the provider settings, the lifecycle drop, the config errors and the routes seeded from docs/trials/mistral-routing.md."""

import ast
import datetime
import os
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
    "PROVIDER_RETIRED",
    "PROVIDER_LIFECYCLE_URL",
    "VIBE_CMD",
    "VIBE_BACKOFF_S",
    "VIBE_RETRIES",
    "VIBE_MAX_PARALLEL",
    "VIBE_TOOL_MAP",
)
# the trial table's role names that differ from the route role: plan-fix copies the fix-plan row
TRIAL_ROLE_OF = {"plan-fix": "fix-plan"}
TODAY = datetime.date(2026, 12, 1)


class RouterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in PROVIDER_KEYS:
            os.environ.pop(literals.TOOL_ENV_PREFIX + name, None)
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

    def test_lifecycle_drops_a_model_retired_on_or_before_today(self):
        self._settings(PROVIDERS=("claude", "vibe"), PROVIDER_RETIRED=(("mistral-large-4-0", "2026-12-01"),))
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "claude")
        self.assertEqual(providers.route("dev", 2, TODAY - datetime.timedelta(days=1))["provider"], "vibe")
        self.assertEqual(providers.route("dev", 2, TODAY + datetime.timedelta(days=1))["provider"], "claude")

    def test_lifecycle_keeps_other_models(self):
        self._settings(PROVIDERS=("claude", "vibe"), PROVIDER_RETIRED=(("some-other-model", "2020-01-01"),))
        self.assertEqual(providers.route("dev", 2, TODAY)["model"], "mistral-large-4-0")

    def test_unknown_role_is_claude(self):
        self._settings(PROVIDERS=("claude", "vibe"))
        row = providers.route("no-such-role", None, TODAY)
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["role"], "no-such-role")

    def test_provider_not_enabled_is_claude(self):
        self._settings(PROVIDERS=("claude",))  # Mistral switched off (CS_PROVIDERS=claude)
        row = providers.route("dev", 2, TODAY)
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["model"], "")

    def test_default_enables_mistral_for_the_routed_roles(self):
        row = providers.route("dev", 2, TODAY)  # default PROVIDERS: claude and vibe (owner decision 2026-12-01)
        self.assertEqual(row["provider"], "vibe")
        self.assertEqual(row["model"], "mistral-large-4-0")

    def test_enabled_provider_returns_the_route_row(self):
        self._settings(PROVIDERS=("claude", "vibe"))
        row = providers.route("dev", 2, TODAY)
        self.assertEqual(row["provider"], "vibe")
        self.assertEqual(row["model"], "mistral-large-4-0")
        self.assertEqual(row["max_turns"], 60)

    def test_unknown_provider_in_routes_raises(self):
        rows = (("dev", 2, "no-such-provider", "m", "medium", 40, 0.5, 900),)
        self._settings(PROVIDER_ROUTES=rows)
        with self.assertRaises(providers.ProviderConfigError):
            providers.route("dev", 2, TODAY)

    def test_unknown_provider_in_fallback_raises(self):
        self._settings(PROVIDER_FALLBACK=(("vibe", "no-such-provider"),))
        with self.assertRaises(providers.ProviderConfigError):
            providers.route("dev", 2, TODAY)

    def test_unknown_provider_in_enabled_list_raises(self):
        self._settings(PROVIDERS=("claude", "no-such-provider"))
        with self.assertRaises(providers.ProviderConfigError):
            providers.route("dev", 2, TODAY)

    def test_routed_roles_default_to_vibe_and_the_others_to_claude(self):
        for row in literals.PROVIDER_ROUTES:
            route = dict(zip(providers.ROUTE_FIELDS, row, strict=True))
            self.assertEqual(providers.route(route["role"], route["tier"], TODAY)["provider"], "vibe", route["role"])
        for role in ("reviewer", "auditor", "architect"):
            self.assertEqual(providers.route(role, None, TODAY)["provider"], "claude", role)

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


PAGE_LARGE_DATED = """Model | Status | Retirement
mistral-large-4-0 | Large 4 | 2027-06-01
mistral-small-latest | Small | no retirement date
"""
PAGE_LARGE_RETIRES_TODAY = "mistral-large-4-0 | Large 4 | 2026-12-01\n"
PAGE_BLOB = (
    "<html><head><meta name='date' content='2025-07-30'></head><body>"
    + "<p>filler</p>" * 100
    + "<table><tr><td>Mistral Large 3</td><td>mistral-large-2512</td><td>2027-04-30</td><td>replaced by mistral-large-4-0</td></tr>"
    + "<tr><td>mistral-large-4-0</td><td>Large 4</td><td>available</td></tr></table></body></html>"
)
PAGE_NO_DATES = "Models: mistral-large-4-0 is available. No retirement planned.\n"


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        page = mock.patch.dict(providers._page_retired)
        page.start()
        self.addCleanup(page.stop)
        settings = mock.patch.object(providers, "tool_setting", side_effect=self._setting)
        settings.start()
        self.addCleanup(settings.stop)
        self.overrides: dict[str, object] = {"PROVIDERS": ("claude", "vibe")}

    def _setting(self, name):
        """-> the override for `name` if the test set one, else the default setting."""
        return self.overrides[name] if name in self.overrides else literals._SETTINGS[name][0]

    def test_lifecycle_report_dates_route_models(self):
        report = providers.lifecycle_report(lambda _url: PAGE_LARGE_DATED, TODAY)
        self.assertEqual(report, [("mistral-large-4-0", "2027-06-01", True)])

    def test_refresh_drops_model_on_page_date_and_names_roles(self):
        lines = providers.refresh_lifecycle(lambda _url: PAGE_LARGE_RETIRES_TODAY, TODAY)
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "claude")
        self.assertEqual(len(lines), 1)
        self.assertIn("mistral-large-4-0", lines[0])
        self.assertIn("2026-12-01", lines[0])
        self.assertIn("dev", lines[0])
        self.assertIn("claude", lines[0])

    def test_refresh_keeps_model_dated_after_today(self):
        lines = providers.refresh_lifecycle(lambda _url: PAGE_LARGE_DATED, TODAY)
        self.assertEqual(lines, [])
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "vibe")

    def test_fetch_error_keeps_static_table(self):
        def unreachable(_url):
            raise OSError("no route to host")

        self.overrides["PROVIDER_RETIRED"] = (("mistral-large-4-0", "2026-06-01"),)
        lines = providers.refresh_lifecycle(unreachable, TODAY)
        self.assertEqual(len(lines), 1)
        self.assertIn("unreachable", lines[0])
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "claude")

    def test_page_markup_blob_does_not_date_a_model(self):
        # the model name and an unrelated date share one huge line of page markup, and the model is only named as a replacement in another model's row
        lines = providers.refresh_lifecycle(lambda _url: PAGE_BLOB, TODAY)
        self.assertFalse([line for line in lines if " retired " in line], lines)
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "vibe")

    def test_page_without_dates_keeps_static_table(self):
        lines = providers.refresh_lifecycle(lambda _url: PAGE_NO_DATES, TODAY)
        self.assertEqual(len(lines), 1)
        self.assertIn("unreachable", lines[0])
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "vibe")

    def test_page_cannot_undo_a_static_retirement(self):
        self.overrides["PROVIDER_RETIRED"] = (("mistral-large-4-0", "2026-06-01"),)
        providers.refresh_lifecycle(lambda _url: PAGE_LARGE_DATED, TODAY)
        self.assertEqual(providers.route("dev", 2, TODAY)["provider"], "claude")

    def test_module_imports_urllib_only_in_default_fetch(self):
        with open(providers.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                self.assertFalse(any(name.startswith("urllib") for name in names), names)

    def test_default_fetch_refuses_a_non_https_url_without_a_network_call(self):
        with self.assertRaises(ValueError):
            providers._default_fetch("file:///etc/passwd")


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
