"""plan_shape_pins: the three plan-time pin warnings (shape_pins tests, config_reference doc, release host_template Deploy line) are silent unless their setting is set, and check_stage reaches them."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage
from pipeline.plan_files import read_entries
from pipeline.plan_shape_pins import CONFIG_DOC_PREFIX, HOST_KEY_PREFIX, SHAPE_PIN_PREFIX, shape_pin_warnings
from tests.support.tmpdirs import tracked_mkdtemp

SHAPE_TEST = "tests/test_render_e2e.py"
SHAPE_SETTING = {"shape_pins": [{"source": "src/render/*.py", "tests": [SHAPE_TEST]}]}
DOC_SETTING = {"config_reference": [{"source": "configuration/*.json", "doc": "docs/config.md"}]}
RELEASE_SETTING = {
    "release": {
        "version_files": [{"path": "VERSION", "pattern": r"(?P<version>\d+\.\d+\.\d+)", "count": 1}],
        "host_template": "deploy/*.env",
    }
}


class ShapePinsTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def configure(self, settings):
        Path(self.root, "pipeline.json").write_text(json.dumps(settings), encoding="utf-8")

    def stage(self, tasks):
        """tasks: {task id: (depends id or None, task file text)}; writes the stage and -> its entries."""
        rows = "".join(f"- {t} stage - review: wave W1" + (f" - depends: {dep}" if dep else "") + "\n" for t, (dep, _) in tasks.items())
        Path(self.d, "TASKS.md").write_text("## Tasks\n" + rows, encoding="utf-8")
        for t, (_, text) in tasks.items():
            Path(self.d, f"{t}.md").write_text(f"# {t}\n{text}", encoding="utf-8")
        return read_entries(self.d)

    def warnings(self, tasks):
        return shape_pin_warnings(self.d, self.stage(tasks), self.root)

    def test_shape_test_missing_from_task_warns(self):
        self.configure(SHAPE_SETTING)
        probs = self.warnings({"task-1": (None, "Predicted paths: src/render/page.py\nGoal: change the page shape\n")})
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith(SHAPE_PIN_PREFIX) and "task-1:" in probs[0] and SHAPE_TEST in probs[0], probs)

    def test_shape_test_listed_in_affected_or_predicted_is_silent(self):
        self.configure(SHAPE_SETTING)
        affected = "Predicted paths: src/render/page.py\nAffected tests: tests/test_render_e2e.py\n"
        predicted = f"Predicted paths: src/render/page.py, {SHAPE_TEST}\n"
        self.assertEqual(self.warnings({"task-1": (None, affected)}), [])
        self.assertEqual(self.warnings({"task-1": (None, predicted)}), [])

    def test_shape_source_not_matched_is_silent(self):
        self.configure(SHAPE_SETTING)
        self.assertEqual(self.warnings({"task-1": (None, "Predicted paths: src/other/page.py\n")}), [])

    def test_doc_missing_from_task_and_dependents_warns(self):
        self.configure(DOC_SETTING)
        probs = self.warnings({"task-1": (None, "Predicted paths: configuration/app.json\n"), "task-2": (None, "Predicted paths: src/x.py\n")})
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith(CONFIG_DOC_PREFIX) and "task-1:" in probs[0] and "docs/config.md" in probs[0], probs)

    def test_doc_predicted_by_dependent_task_is_silent(self):
        self.configure(DOC_SETTING)
        tasks = {
            "task-1": (None, "Predicted paths: configuration/app.json\n"),
            "task-2": ("task-1", "Predicted paths: docs/config.md\n"),
        }
        self.assertEqual(self.warnings(tasks), [])

    def test_doc_predicted_by_unrelated_task_still_warns(self):
        self.configure(DOC_SETTING)
        tasks = {
            "task-1": (None, "Predicted paths: configuration/app.json\n"),
            "task-2": (None, "Predicted paths: docs/config.md\n"),
        }
        probs = self.warnings(tasks)
        self.assertTrue(any(p.startswith(CONFIG_DOC_PREFIX) and "task-1:" in p for p in probs), probs)

    def test_host_template_edit_without_deploy_line_warns(self):
        self.configure(RELEASE_SETTING)
        probs = self.warnings({"task-1": (None, "Predicted paths: deploy/host.env\nGoal: add the new key\n")})
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith(HOST_KEY_PREFIX) and "task-1:" in probs[0], probs)

    def test_host_template_edit_with_deploy_line_is_silent(self):
        self.configure(RELEASE_SETTING)
        text = "Predicted paths: deploy/host.env\nDeploy: copy the new key into the kept host config by hand\n"
        self.assertEqual(self.warnings({"task-1": (None, text)}), [])

    def test_unset_settings_are_silent(self):
        text = "Predicted paths: src/render/page.py, configuration/app.json, deploy/host.env\n"
        self.assertEqual(self.warnings({"task-1": (None, text)}), [])
        self.configure({})
        self.assertEqual(self.warnings({"task-1": (None, text)}), [])

    def test_check_stage_reaches_shape_warning(self):
        self.configure(SHAPE_SETTING)
        self.stage({"task-1": (None, "Predicted paths: src/render/page.py\nGoal: change the page shape\n")})
        probs = plan_check_stage.check_stage(self.d, repo=self.root)[1]
        self.assertTrue(any(p.startswith(SHAPE_PIN_PREFIX) and "task-1:" in p for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
