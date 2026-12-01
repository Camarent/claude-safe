"""configuration.provider_literals: the provider settings parse their rows, and literals.tool_setting loads them with their defaults."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from pipeline.configuration import literals, provider_literals


class ProviderSettingLoadTest(unittest.TestCase):
    def _load(self, name):
        """-> tool_setting(name) run from a fresh workspace with no pipeline.json and no CS_ override of the name."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(tmp.name)
        with mock.patch.dict(os.environ):
            os.environ.pop(literals.TOOL_ENV_PREFIX + name, None)
            return literals.tool_setting(name)

    def test_vibe_env_allow_loads_default(self):
        self.assertEqual(self._load("VIBE_ENV_ALLOW"), literals.VIBE_ENV_ALLOW)

    def test_provider_routes_loads_default(self):
        self.assertEqual(self._load("PROVIDER_ROUTES"), literals.PROVIDER_ROUTES)


class ProviderParserTest(unittest.TestCase):
    def test_providers_env_comma_list(self):
        self.assertEqual(provider_literals._providers(" claude, vibe ,"), ("claude", "vibe"))

    def test_providers_rejects_empty(self):
        with self.assertRaises(ValueError):
            provider_literals._providers([])

    def test_names_rejects_blank_name(self):
        with self.assertRaises(ValueError):
            provider_literals._names(["PATH", " "])

    def test_provider_fallback_row(self):
        self.assertEqual(provider_literals._provider_fallback([["vibe", "claude"]]), (("vibe", "claude"),))

    def test_provider_fallback_rejects_triple(self):
        with self.assertRaises(ValueError):
            provider_literals._provider_fallback([["vibe", "claude", "x"]])

    def test_provider_routes_row_parses_tier_and_numbers(self):
        row = ["dev", None, "vibe", "m", "low", 5, 0.5, 60]
        self.assertEqual(provider_literals._provider_routes([row]), (("dev", None, "vibe", "m", "low", 5, 0.5, 60),))

    def test_provider_routes_rejects_bool_turns(self):
        with self.assertRaises(ValueError):
            provider_literals._provider_routes([["dev", None, "vibe", "m", "low", True, 0.5, 60]])

    def test_retired_accepts_iso_date(self):
        self.assertEqual(provider_literals._retired([["m-1", "2026-01-31"]]), (("m-1", "2026-01-31"),))

    def test_retired_rejects_bad_date(self):
        with self.assertRaises(ValueError):
            provider_literals._retired([["m-1", "31/01/2026"]])


if __name__ == "__main__":
    unittest.main()
