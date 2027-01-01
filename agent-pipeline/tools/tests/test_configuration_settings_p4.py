"""The sources of the settings: the defaults, pipeline.json, pipeline.local.json and the env override, each over the one before."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.configuration.env import ENV_OVERRIDES, LOCAL_CONFIG_FILE
from pipeline.configuration.errors import ConfigError
from pipeline.configuration.project import project


class PerRunOverridesTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(ENV_OVERRIDES, None)

    def _ws(self, files):
        """-> a fresh workspace dir holding {name: text} files."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            with open(os.path.join(tmp.name, name), "w", encoding="utf-8") as f:
                f.write(text)
        return tmp.name

    def _write(self, ws, name, text):
        with open(os.path.join(ws, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_order_is_defaults_then_pipeline_json_then_local_then_env(self):
        ws = self._ws(
            {"pipeline.json": json.dumps({"quick_check": "json", "build": ["json"]}), LOCAL_CONFIG_FILE: json.dumps({"build": ["local"], "max_tasks": 7})}
        )
        os.environ[ENV_OVERRIDES] = json.dumps({"dev_end_check_cmd": "env"})
        cfg = project(ws)
        self.assertEqual((cfg["dev_end_check_cmd"], cfg["acceptance_prep"], cfg["max_tasks"]), ("env", ["local"], 7))

    def test_local_file_without_pipeline_json_overlays_defaults(self):
        cfg = project(self._ws({LOCAL_CONFIG_FILE: json.dumps({"ci_available": False})}))
        self.assertIs(cfg["ci_available"], False)

    def test_local_file_change_shows_at_once(self):
        ws = self._ws({LOCAL_CONFIG_FILE: json.dumps({"phase_size": 3})})
        self.assertEqual(project(ws)["phase_size"], 3)
        self._write(ws, LOCAL_CONFIG_FILE, json.dumps({"phase_size": 14}))
        self.assertEqual(project(ws)["phase_size"], 14)

    def test_env_change_shows_at_once(self):
        ws = self._ws({})
        os.environ[ENV_OVERRIDES] = json.dumps({"phase_size": 3})
        self.assertEqual(project(ws)["phase_size"], 3)
        os.environ[ENV_OVERRIDES] = json.dumps({"phase_size": 14})
        self.assertEqual(project(ws)["phase_size"], 14)

    def test_broken_local_file_raises_naming_it(self):
        for text in ("{not json", "[1, 2]"):
            with self.subTest(text=text):
                ws = self._ws({LOCAL_CONFIG_FILE: text})
                with self.assertRaisesRegex(ConfigError, LOCAL_CONFIG_FILE):
                    project(ws)

    def test_broken_env_raises_naming_the_variable(self):
        for text in ("{not json", "[1, 2]"):
            with self.subTest(text=text):
                os.environ[ENV_OVERRIDES] = text
                with self.assertRaisesRegex(ConfigError, ENV_OVERRIDES):
                    project(self._ws({}))

    def test_a_switch_off_via_env_leaves_the_local_file(self):
        ws = self._ws({LOCAL_CONFIG_FILE: json.dumps({"empty_test_gate": True})})
        os.environ[ENV_OVERRIDES] = json.dumps({"empty_test_gate": False})
        cfg = project(ws)
        self.assertIs(cfg["empty_test_gate"], False)
        with open(os.path.join(ws, LOCAL_CONFIG_FILE), encoding="utf-8") as f:
            self.assertIs(json.load(f)["empty_test_gate"], True)

    def test_unrelated_env_var_is_ignored(self):
        ws = self._ws({"pipeline.json": json.dumps({"branch": "json"})})
        os.environ["PIPELINE_OVERRIDES_DECOY"] = json.dumps({"branch": "decoy"})
        self.assertEqual(project(ws)["branch_release"], "json")

    def test_gitignore_lists_the_local_file(self):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        with open(os.path.join(repo, ".gitignore"), encoding="utf-8") as f:
            self.assertIn(LOCAL_CONFIG_FILE, [line.strip() for line in f])


if __name__ == "__main__":
    unittest.main()
