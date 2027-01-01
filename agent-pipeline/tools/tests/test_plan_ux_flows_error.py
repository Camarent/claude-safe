"""A UI file of a stage with the `ui` flag that no flow covers is an error; without the flag it stays a warning."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_publish
from tests.support.tmpdirs import tracked_mkdtemp

FLOWS = [{"name": "home", "covers": ["web/home.js"], "actions": []}]


class UxFlowsUiErrorTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        Path(self.root, "pipeline.local.json").write_text(json.dumps({"ux_flows": "flows.json"}), encoding="utf-8")
        Path(self.root, "flows.json").write_text(json.dumps(FLOWS), encoding="utf-8")

    def run_check(self, tasks_text):
        Path(self.d, "TASKS.md").write_text(tasks_text, encoding="utf-8")
        with mock.patch.object(plan_check_publish, "stage_produced", return_value=["web/home.js", "web/other.js"]):
            return plan_check_publish.ux_flows_findings(self.d, [], self.root)

    def test_ui_flag_makes_uncovered_ui_file_an_error(self):
        got = self.run_check("flags: ui\n")
        self.assertEqual(len(got), 1)
        self.assertIn("web/other.js", got[0])
        self.assertEqual(plan_check.errors_of(got), got)

    def test_without_ui_flag_uncovered_ui_file_stays_a_warning(self):
        got = self.run_check("flags: docs\n")
        self.assertEqual(len(got), 1)
        self.assertIn("web/other.js", got[0])
        self.assertEqual(plan_check.errors_of(got), [])

    def test_ui_flag_with_every_ui_file_covered_has_no_error(self):
        with mock.patch.object(plan_check_publish, "stage_produced", return_value=["web/home.js"]):
            got = plan_check_publish.ux_flows_findings(self.d, [], self.root)
        self.assertEqual(got, [])


if __name__ == "__main__":
    unittest.main()
