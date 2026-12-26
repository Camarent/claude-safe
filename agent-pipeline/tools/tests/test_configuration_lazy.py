"""pipeline.configuration resolves names lazily: unpatched imports work, mock.patch restores, unknown names raise AttributeError."""

import importlib
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class ConfigurationLazyTest(unittest.TestCase):
    def test_private_name_imports_unpatched(self):
        project_mod = importlib.import_module("pipeline.configuration.project")
        from pipeline.configuration.project import _PROJECT_CACHE

        self.assertIs(_PROJECT_CACHE, project_mod._PROJECT_CACHE)

    def test_constant_imports_unpatched(self):
        from pipeline.configuration import LIMIT_FALLBACK_S

        limits = importlib.import_module("pipeline.configuration.limits")
        self.assertIs(LIMIT_FALLBACK_S, limits.LIMIT_FALLBACK_S)

    def test_resolved_name_is_cached_in_module_globals(self):
        import pipeline.configuration as configuration

        self.addCleanup(configuration.__dict__.pop, "LIMIT_FALLBACK_S", None)
        configuration.__dict__.pop("LIMIT_FALLBACK_S", None)
        first = configuration.LIMIT_FALLBACK_S
        self.assertIs(configuration.__dict__["LIMIT_FALLBACK_S"], first)

    def test_patch_restores_original(self):
        project_mod = importlib.import_module("pipeline.configuration.project")
        original = project_mod._PROJECT_CACHE
        with mock.patch("pipeline.configuration.project._PROJECT_CACHE", {"patched": True}):
            self.assertEqual(project_mod._PROJECT_CACHE, {"patched": True})
        self.assertIs(project_mod._PROJECT_CACHE, original)

    def test_patch_restores_constant(self):
        import pipeline.configuration as configuration
        from pipeline.configuration import limits

        with mock.patch("pipeline.configuration.LIMIT_FALLBACK_S", new=42):
            self.assertEqual(configuration.LIMIT_FALLBACK_S, 42)
        self.assertIs(configuration.LIMIT_FALLBACK_S, limits.LIMIT_FALLBACK_S)

    def test_unknown_name_raises_attribute_error(self):
        import pipeline.configuration as configuration

        missing = "NO_SUCH_CONSTANT_FOR_LAZY_TEST"
        with self.assertRaises(AttributeError):
            getattr(configuration, missing)

    def test_dir_lists_submodule_names(self):
        import pipeline.configuration as configuration

        self.assertIn("LIMIT_FALLBACK_S", dir(configuration))
        self.assertIn("_PROJECT_CACHE", dir(configuration))


if __name__ == "__main__":
    unittest.main()
