"""configuration.literals: each named tool setting has its default, an env override, an override under `tool_settings`, and a bad value that falls back."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.configuration import LIMIT_SETTINGS, gitbranch, literals, provider_literals

SWALLOWED = "pipeline.util.swallowed"
OTHERS = {"CI_PATH": ("/opt/bin", "/opt/bin", ""), "PROVIDERS": ("claude, vibe", ("claude", "vibe"), [])}  # name -> (text, its value, a bad value)


class ToolSettingTest(unittest.TestCase):
    def _resolve(self, name, env=None, block=None):
        """-> tool_setting(name) run from a fresh workspace holding pipeline.local.json `tool_settings` = block (None = no file)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        if block is not None:
            with open(os.path.join(tmp.name, "pipeline.local.json"), "w", encoding="utf-8") as f:
                json.dump({literals.TOOL_SETTINGS_KEY: block}, f)
        var = literals.TOOL_ENV_PREFIX + name
        with mock.patch.dict(os.environ):
            os.environ.pop(var, None)
            if env is not None:
                os.environ[var] = env
            with mock.patch("os.getcwd", return_value=tmp.name):
                return literals.tool_setting(name)

    def test_the_settings_are_the_limits_the_ci_path_and_the_providers(self):
        """A new tool setting needs a reason: a constant serves every project."""
        self.assertEqual(sorted(literals._SETTINGS), sorted([*LIMIT_SETTINGS, *OTHERS]))

    def test_each_setting_takes_the_env_over_the_file_over_the_default(self):
        for name, (default, key, _parser) in literals._SETTINGS.items():
            text, value, bad = OTHERS.get(name, ("3", 3, 0))
            with self.subTest(name):
                self.assertEqual(self._resolve(name), default)
                self.assertEqual(self._resolve(name, env=text), value)
                self.assertEqual(self._resolve(name, block={key: list(value) if isinstance(value, tuple) else value}), value)
                self.assertEqual(self._resolve(name, env=text, block={key: bad}), value)
                with mock.patch(SWALLOWED) as sw:
                    self.assertEqual(self._resolve(name, block={key: bad}), default)
                sw.assert_called_once()

    def test_a_limit_that_is_no_number_above_zero_falls_back(self):
        for bad in (0, -5, "nan", True, "soon"):
            with self.subTest(bad=bad), mock.patch(SWALLOWED) as sw:
                self.assertEqual(self._resolve("SCRIPT_TIMEOUT_S", block={"script_timeout_s": bad}), 1800.0)
            sw.assert_called_once()

    def test_the_providers_are_a_list_of_names(self):
        self.assertEqual(provider_literals.providers(" claude, vibe ,"), ("claude", "vibe"))
        for bad in ([], ["claude", " "], ","):
            with self.subTest(bad), self.assertRaises(ValueError):
                provider_literals.providers(bad)

    def test_the_advice_names_the_place_the_owner_can_set(self):
        self.assertEqual(literals.setting_home("script_timeout_s"), "limits.command_s in pipeline.json")
        self.assertEqual(literals.setting_home("session_timeout_s"), "tool_settings.session_timeout_s in pipeline.local.json")

    def test_git_dirs_pair(self):
        """git_dirs takes exactly two `rev-parse` lines (git dir, common dir); any other line count gives ("", "")."""
        repo = "/nonexistent/test-repo"
        with mock.patch.dict(gitbranch.GIT_DIRS_CACHE, {}, clear=True), mock.patch.object(gitbranch, "_git_out", return_value="/r/.git\n/r/.git"):
            self.assertEqual(gitbranch.git_dirs(repo), ("/r/.git", "/r/.git"))
        with mock.patch.dict(gitbranch.GIT_DIRS_CACHE, {}, clear=True), mock.patch.object(gitbranch, "_git_out", return_value="/r/.git\n/r/.git\n/extra"):
            self.assertEqual(gitbranch.git_dirs(repo), ("", ""))
        with mock.patch.dict(gitbranch.GIT_DIRS_CACHE, {}, clear=True), mock.patch.object(gitbranch, "_git_out", return_value="/r/.git"):
            self.assertEqual(gitbranch.git_dirs(repo), ("", ""))


if __name__ == "__main__":
    unittest.main()
