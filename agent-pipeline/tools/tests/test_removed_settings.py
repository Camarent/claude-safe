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

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline.configuration import PROJECT_DEFAULTS, project
from pipeline.configuration.removed import REMOVED_SETTINGS


class RemovedSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def write(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps(values), encoding="utf-8")

    def test_each_removed_key_is_left_out_and_named_once(self):
        self.write(repo="code", **dict.fromkeys(REMOVED_SETTINGS, False))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            cfg = project(self.root)
        self.assertEqual(cfg["repo"], "code")
        self.assertEqual([key for key in REMOVED_SETTINGS if key in cfg or key in PROJECT_DEFAULTS], [])
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), len(REMOVED_SETTINGS))
        for key, now in REMOVED_SETTINGS.items():
            self.assertEqual(sum(f"`{key}` is gone and is ignored: {now}" in line for line in lines), 1, key)

    def test_a_file_without_one_says_nothing(self):
        self.write(repo="code")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            project(self.root)
        self.assertEqual(err.getvalue(), "")

    def test_the_plan_check_names_it_and_goes_on(self):
        self.write(entry_probe=True)
        stage = Path(self.root, ".work", "f")
        stage.mkdir(parents=True)
        (stage / "TASKS.md").write_text("# f\n\n## Tasks\n", encoding="utf-8")
        cmd = [sys.executable, os.path.join(TOOLS, "plan.py"), "--dir", self.root, "check", "--stage", "f"]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60, cwd=self.root)
        self.assertIn("the setting `entry_probe` is gone and is ignored: no probe runs", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
