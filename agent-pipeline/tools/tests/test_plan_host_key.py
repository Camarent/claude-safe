"""plan_host_key: an edit of the release host template without a Deploy line is a warning, silent when the project names no template, and check_stage reaches it."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage
from pipeline.plan_files import read_entries
from pipeline.plan_host_key import HOST_KEY_PREFIX, host_key_warnings
from tests.support.tmpdirs import tracked_mkdtemp

RELEASE = {
    "release": {
        "version_files": [{"path": "VERSION", "pattern": r"(?P<version>\d+\.\d+\.\d+)", "count": 1}],
        "host_template": "deploy/*.env",
    }
}
EDIT = "Predicted paths: deploy/host.env\nGoal: add the new key\n"


class HostKeyTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def warnings(self, text, settings=None):
        """-> the warnings of a stage with one task file TEXT in a project with the file SETTINGS (None: no file)."""
        if settings is not None:
            Path(self.root, "pipeline.json").write_text(json.dumps(settings), encoding="utf-8")
        Path(self.d, "TASKS.md").write_text("## Tasks\n- task-1 stage - review: task\n", encoding="utf-8")
        Path(self.d, "task-1.md").write_text(f"# task-1\n{text}", encoding="utf-8")
        return host_key_warnings(self.d, read_entries(self.d), self.root)

    def test_an_edit_without_a_deploy_line_warns(self):
        probs = self.warnings(EDIT, RELEASE)
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith(f"{HOST_KEY_PREFIX}task-1:"), probs)
        self.assertIn(probs[0], plan_check_stage.check_stage(self.d, repo=self.root)[1])

    def test_an_edit_with_a_deploy_line_or_of_another_file_is_silent(self):
        self.assertEqual(self.warnings(EDIT + "Deploy: copy the new key into the kept host config by hand\n", RELEASE), [])
        self.assertEqual(self.warnings("Predicted paths: src/a.py\n", RELEASE), [])

    def test_no_template_is_silent(self):
        self.assertEqual(self.warnings(EDIT), [])
        self.assertEqual(self.warnings(EDIT, {}), [])


if __name__ == "__main__":
    unittest.main()
