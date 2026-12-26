"""plan_testcmd.check_gate_usage: a Test: line must pass a gate script only the paths and tier names its gate_usage entry allows."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_testcmd
from pipeline.configuration import GATE_USAGE_PREFIX, ConfigError, gate_usage_of

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
SCRIPT = "scripts/gate.sh"  # gate script with a gate_usage entry
OTHER = "scripts/other.sh"  # script with no gate_usage entry: never checked
USAGE = {SCRIPT: {"paths": False}}
TIERS = {SCRIPT: {"paths": True, "tiers": ["fast", "full"]}}
FLAGGED = {SCRIPT: {"path_flags": ["--py"]}}  # a path is allowed only right after --py


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = os.path.join(td.name, ".work", "s")
        os.makedirs(self.d)

    def task(self, test_line):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(f"Predicted paths: a.py\n{test_line}\n")

    def check(self, usage, test_line):
        self.task(test_line)
        with mock.patch.object(plan_testcmd, "project", return_value={"gate_usage": usage}):
            return plan_testcmd.check_gate_usage(self.d, TID, self.d)

    def test_script_without_paths_given_a_path_is_an_error(self):
        got = self.check(USAGE, f"Test: {SCRIPT} tests/test_x.py")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(GATE_USAGE_PREFIX), got[0])
        self.assertIn(TID, got[0])
        self.assertEqual(plan_check.errors_of(got), got)

    def test_script_without_paths_called_bare_passes(self):
        self.assertEqual(self.check(USAGE, f"Test: `{SCRIPT}`"), [])

    def test_script_called_by_path_is_checked_too(self):
        for line in (f"Test: ./{SCRIPT} tests/test_x.py", f'Test: "$root/{SCRIPT}" tests/test_x.py'):
            got = self.check(USAGE, line)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(GATE_USAGE_PREFIX), got[0])

    def test_longer_name_ending_in_script_is_not_the_script(self):
        self.assertEqual(self.check(USAGE, f"Test: x{SCRIPT} tests/test_x.py"), [])

    def test_gate_usage_wired_into_task_file_problems(self):
        self.task(f"Test: {SCRIPT} tests/test_x.py")
        e = {"id": TID, "depends": [], "wave": 1}
        with mock.patch.object(plan_testcmd, "project", return_value={"gate_usage": USAGE}):
            probs = plan_check_stage._task_file_problems(self.d, e, [e], self.d, [], None, set())
        self.assertTrue(any(p.startswith(GATE_USAGE_PREFIX) for p in probs), probs)

    def test_tiers_set_and_none_named_is_an_error(self):
        got = self.check(TIERS, f"Test: {SCRIPT} --verbose")
        self.assertEqual(len(got), 1, got)
        self.assertIn("fast, full", got[0])

    def test_tier_named_passes(self):
        self.assertEqual(self.check(TIERS, f"Test: {SCRIPT} full"), [])

    def test_decoy_script_not_listed_takes_a_path_and_passes(self):
        self.assertEqual(self.check(USAGE, f"Test: {OTHER} tests/test_x.py"), [])

    def test_no_gate_usage_key_is_no_check(self):
        self.task(f"Test: {SCRIPT} tests/test_x.py")
        with mock.patch.object(plan_testcmd, "project", return_value={}):
            self.assertEqual(plan_testcmd.check_gate_usage(self.d, TID, self.d), [])

    def test_gate_usage_not_an_object_is_a_config_error(self):
        with self.assertRaises(ConfigError):
            gate_usage_of({"gate_usage": ["x"]})

    def test_paths_not_a_bool_is_a_config_error(self):
        with self.assertRaises(ConfigError):
            gate_usage_of({"gate_usage": {SCRIPT: {"paths": "false"}}})

    def test_tiers_not_a_list_is_a_config_error(self):
        with self.assertRaises(ConfigError):
            gate_usage_of({"gate_usage": {SCRIPT: {"tiers": "fast"}}})

    def test_tiers_with_a_non_string_is_a_config_error(self):
        with self.assertRaises(ConfigError):
            gate_usage_of({"gate_usage": {SCRIPT: {"tiers": ["fast", 1]}}})

    def test_script_allowing_paths_given_a_path_passes(self):
        allowed = {SCRIPT: {"paths": True}}
        self.assertEqual(self.check(allowed, f"Test: {SCRIPT} tests/test_x.py"), [])

    def test_path_after_a_flag_that_takes_no_path_is_an_error(self):
        got = self.check(FLAGGED, f"Test: {SCRIPT} --browser tests/browser/x.py")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(GATE_USAGE_PREFIX), got[0])

    def test_path_after_a_path_flag_passes(self):
        self.assertEqual(self.check(FLAGGED, f"Test: {SCRIPT} --py tests/test_x.py"), [])

    def test_path_with_no_flag_before_it_is_an_error(self):
        got = self.check(FLAGGED, f"Test: {SCRIPT} tests/test_x.py")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(GATE_USAGE_PREFIX), got[0])

    def test_path_flags_not_a_list_of_strings_is_a_config_error(self):
        for bad in ("--py", ["--py", 1]):
            with self.subTest(bad=bad), self.assertRaises(ConfigError):
                gate_usage_of({"gate_usage": {SCRIPT: {"path_flags": bad}}})
