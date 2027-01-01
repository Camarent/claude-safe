"""A project file that still sets a removed setting loads: the key is left out, and one line says that it is gone and what happens now."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline.configuration import ENV_AGENT_SESSION, PROJECT_DEFAULTS, project
from pipeline.configuration.literals import _SETTINGS
from pipeline.configuration.removed import CONSTANT_SETTINGS, REMOVED_SETTINGS

PROJECT_MODULE = sys.modules["pipeline.configuration.project"]  # the package attribute of that name is the function


class RemovedSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        told: Any = mock.patch.object(PROJECT_MODULE, "_TOLD_REMOVED", set())
        told.start()
        self.addCleanup(told.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_AGENT_SESSION, None)

    def write(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps(values), encoding="utf-8")

    def test_each_removed_key_is_left_out_and_named_once(self):
        names = [key for key in REMOVED_SETTINGS if "." not in key]
        below = [key.partition(".")[2] for key in REMOVED_SETTINGS if "." in key]
        self.write(branch_release="code", tool_settings=dict.fromkeys(below, 1), **dict.fromkeys(names, False))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            cfg = project(self.root)
        self.assertEqual((cfg["branch_release"], cfg["tool_settings"]), ("code", {}))
        self.assertEqual({key: cfg[key] for key in names if key in cfg}, {key: PROJECT_DEFAULTS[key] for key in names if key in PROJECT_DEFAULTS})
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertEqual([key for key in REMOVED_SETTINGS if err.getvalue().count(f"`{key}`") != 1], [])

    def test_a_name_without_a_constant_is_in_no_default(self):
        stays = {*PROJECT_DEFAULTS, *(f"tool_settings.{row[1]}" for row in _SETTINGS.values())}
        self.assertEqual(sorted((REMOVED_SETTINGS.keys() - CONSTANT_SETTINGS) & stays), [])

    def test_the_local_file_and_the_override_still_set_a_constant(self):
        self.write(max_tasks=3, phase_size=3)
        Path(self.root, "pipeline.local.json").write_text('{"max_tasks": 4, "prereview": true}', encoding="utf-8")
        env = mock.patch.dict(os.environ, {"PIPELINE_OVERRIDES": '{"phase_size": 5}'})
        with env, contextlib.redirect_stderr(io.StringIO()) as err:
            cfg = project(self.root)
        self.assertEqual((cfg["max_tasks"], cfg["phase_size"], "prereview" in cfg), (4, 5, False))
        self.assertIn("pipeline.local.json: ignored, no longer a project setting: `prereview`;", err.getvalue())

    def test_a_second_folder_with_the_same_file_says_nothing_more(self):
        self.write(entry_probe=True)
        job = Path(self.root, "job")
        job.mkdir()
        (job / "pipeline.json").write_text('{"entry_probe": true}', encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            found = [project(self.root), project(str(job))]
        self.assertEqual(err.getvalue().count("`entry_probe`"), 1)
        self.assertEqual([cfg for cfg in found if "entry_probe" in cfg], [])

    def test_an_agent_session_gets_no_line(self):
        self.write(entry_probe=True)
        with mock.patch.dict(os.environ, {ENV_AGENT_SESSION: "1"}), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertNotIn("entry_probe", project(self.root))
        self.assertEqual(err.getvalue(), "")

    def test_a_file_without_one_says_nothing(self):
        self.write(branch_release="code")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            project(self.root)
        self.assertEqual(err.getvalue(), "")

    def test_the_plan_check_names_it_and_goes_on(self):
        self.write(entry_probe=True)
        stage = Path(self.root, ".work", "f")
        stage.mkdir(parents=True)
        (stage / "TASKS.md").write_text("# f\n\n## Tasks\n", encoding="utf-8")
        cmd = [sys.executable, os.path.join(TOOLS, "plan.py"), "check", "--dir", self.root, "--stage", "f"]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60, cwd=self.root)
        self.assertIn("`entry_probe` is ignored: no probe runs", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
