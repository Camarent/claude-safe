"""red_base_block: gates run with the merge gate kind (script time limit), a timed-out gate is named TIMED OUT with its own last line, and a timed-out base never passes."""

import argparse
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import branches
from pipeline.configuration import (
    ENV_GATE_KIND,
    ENV_SCRIPT_TIMEOUT,
    GATE_KIND_MERGE,
    PREFLIGHT_MARKER,
    RED_BASE_LAST_LINE,
    RED_BASE_TIMEOUT_LAST_LINE,
)
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

TIMEOUT_GATE = "sh -c 'exit 124'"  # exit 124: the timeout(1) convention a gate time limit reports


class PreflightTimeoutTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        git(self.d, "init", "-q", "-b", "master")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "seed")
        self.a = argparse.Namespace(dir=self.d, stage="s1", feature="", dry_run=False)

    def set_gates(self, gates):
        with open(os.path.join(self.d, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump({"gates": [{"name": n, "cmd": c} for n, c in gates]}, f)

    def marker(self):
        return os.path.join(self.d, ".work", "s1", PREFLIGHT_MARKER)

    def test_gate_process_sees_the_merge_gate_kind(self):
        self.set_gates([("kind", f"sh -c 'test \"${ENV_GATE_KIND}\" = {GATE_KIND_MERGE}'")])
        with mock.patch.dict(os.environ):
            os.environ.pop(ENV_GATE_KIND, None)
            self.assertEqual(branches.red_base_block(self.a), "")

    def test_timed_out_gate_is_named_timed_out_and_the_last_line_is_the_timeout_line(self):
        self.set_gates([("slow", TIMEOUT_GATE)])
        msg = branches.red_base_block(self.a)
        self.assertIn("gate slow: TIMED OUT", msg)
        self.assertNotIn("FAILED", msg)
        self.assertEqual(msg.splitlines()[-1], RED_BASE_TIMEOUT_LAST_LINE.format(gate="slow", env=ENV_SCRIPT_TIMEOUT), msg)
        self.assertNotIn("base is red", msg)

    def test_timed_out_gate_first_keeps_the_red_last_line_for_the_failed_gate(self):
        self.set_gates([("slow", TIMEOUT_GATE), ("broken", "false")])
        msg = branches.red_base_block(self.a)
        self.assertIn("gate slow: TIMED OUT", msg)
        self.assertIn("gate broken: FAILED", msg)
        self.assertEqual(msg.splitlines()[-1], RED_BASE_LAST_LINE.format(gate="broken"), msg)

    def test_timed_out_base_writes_no_marker_and_a_known_red_id_does_not_pass_it(self):
        self.set_gates([("slow", TIMEOUT_GATE)])
        self.a.known_red = ["slow"]
        self.assertNotEqual(branches.red_base_block(self.a), "")
        self.assertFalse(os.path.exists(self.marker()))


if __name__ == "__main__":
    unittest.main()
