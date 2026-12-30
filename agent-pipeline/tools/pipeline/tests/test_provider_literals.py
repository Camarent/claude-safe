"""configuration.provider_literals: the provider settings parse their rows, and literals.tool_setting loads them with their defaults."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from pipeline.configuration import literals, provider_literals


class ProviderSettingLoadTest(unittest.TestCase):
    def _load(self, name, env=None, tool_settings=None):
        """-> tool_setting(name) run from a fresh workspace: pipeline.json holds {tool_settings: tool_settings} when given, and CS_<name> is set to env when given (else removed)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(tmp.name)
        if tool_settings is not None:
            with open(os.path.join(tmp.name, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump({literals.TOOL_SETTINGS_KEY: tool_settings}, f)
        with mock.patch.dict(os.environ):
            os.environ.pop(literals.TOOL_ENV_PREFIX + name, None)
            if env is not None:
                os.environ[literals.TOOL_ENV_PREFIX + name] = env
            return literals.tool_setting(name)

    def test_vibe_env_allow_loads_default(self):
        self.assertEqual(self._load("VIBE_ENV_ALLOW"), literals.VIBE_ENV_ALLOW)

    def test_vibe_env_allow_pipeline_json_read(self):
        self.assertEqual(self._load("VIBE_ENV_ALLOW", tool_settings={"vibe_env_allow": ["PATH"]}), ("PATH",))

    def test_vibe_env_allow_env_not_read(self):
        # VIBE_ENV_ALLOW has env_ok False in _SETTINGS: CS_VIBE_ENV_ALLOW is ignored, the default stays
        self.assertEqual(self._load("VIBE_ENV_ALLOW", env="PATH"), literals.VIBE_ENV_ALLOW)

    def test_provider_routes_loads_default(self):
        self.assertEqual(self._load("PROVIDER_ROUTES"), literals.PROVIDER_ROUTES)

    def test_provider_routes_pipeline_json_read(self):
        row = ["dev", None, "claude", "m", "low", 5, 60]
        self.assertEqual(
            self._load("PROVIDER_ROUTES", tool_settings={"provider_routes": [row]}),
            provider_literals.provider_routes([row]),
        )

    def test_a_route_row_that_still_has_a_price_cap_is_read_without_it(self):
        for price in (0.5, 0, None):
            with self.subTest(price):
                old = [["dev", 2, "vibe", "m", "low", 5, price, 60]]
                self.assertEqual(self._load("PROVIDER_ROUTES", tool_settings={"provider_routes": old}), (("dev", 2, "vibe", "m", "low", 5, 60.0),))

    def test_provider_routes_env_not_read(self):
        # PROVIDER_ROUTES has env_ok False in _SETTINGS: CS_PROVIDER_ROUTES is ignored, the default stays
        self.assertEqual(self._load("PROVIDER_ROUTES", env="[]"), literals.PROVIDER_ROUTES)

    def test_provider_fallback_loads_default(self):
        self.assertEqual(self._load("PROVIDER_FALLBACK"), literals.PROVIDER_FALLBACK)

    def test_provider_fallback_pipeline_json_read(self):
        self.assertEqual(
            self._load("PROVIDER_FALLBACK", tool_settings={"provider_fallback": [["vibe", "claude"]]}),
            provider_literals.provider_fallback([["vibe", "claude"]]),
        )

    def test_provider_fallback_env_not_read(self):
        # PROVIDER_FALLBACK has env_ok False in _SETTINGS: CS_PROVIDER_FALLBACK is ignored, the default stays.
        # A string never parses as fallback rows, so a read env would only show as a swallowed parse error: trap that.
        with mock.patch("pipeline.util.swallowed") as swallowed:
            value = self._load("PROVIDER_FALLBACK", env="vibe:claude")
        self.assertEqual(value, literals.PROVIDER_FALLBACK)
        swallowed.assert_not_called()

    def test_providers_loads_default(self):
        self.assertEqual(self._load("PROVIDERS"), literals.PROVIDERS)

    def test_providers_env_read(self):
        self.assertEqual(self._load("PROVIDERS", env="vibe"), ("vibe",))

    def test_providers_pipeline_json_read(self):
        self.assertEqual(self._load("PROVIDERS", tool_settings={"providers": ["claude"]}), ("claude",))


class ProviderParserTest(unittest.TestCase):
    def test_providers_env_comma_list(self):
        self.assertEqual(provider_literals.providers(" claude, vibe ,"), ("claude", "vibe"))

    def test_providers_rejects_empty(self):
        with self.assertRaises(ValueError):
            provider_literals.providers([])

    def test_names_rejects_blank_name(self):
        with self.assertRaises(ValueError):
            provider_literals.names(["PATH", " "])

    def test_provider_fallback_row(self):
        self.assertEqual(provider_literals.provider_fallback([["vibe", "claude"]]), (("vibe", "claude"),))

    def test_provider_fallback_rejects_triple(self):
        with self.assertRaises(ValueError):
            provider_literals.provider_fallback([["vibe", "claude", "x"]])

    def test_provider_routes_row_parses_tier_and_numbers(self):
        row = ["dev", None, "vibe", "m", "low", 5, 0.5, 60]
        self.assertEqual(provider_literals.provider_routes([row]), (("dev", None, "vibe", "m", "low", 5, 0.5, 60),))

    def test_provider_routes_rejects_bool_turns(self):
        with self.assertRaises(ValueError):
            provider_literals.provider_routes([["dev", None, "vibe", "m", "low", True, 0.5, 60]])


if __name__ == "__main__":
    unittest.main()
