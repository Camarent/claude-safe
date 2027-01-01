"""The red-base preflight passes when every red gate fails only on known-red test ids, and blocks otherwise."""

import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import branches
from pipeline.backlog_file import BacklogStore
from pipeline.configuration import BACKLOG_NOTES_PATH, KNOWN_RED_BACKLOG_DONE, PREFLIGHT_MARKER
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

KNOWN = "tests/test_x.py::TestC::test_m"
FAILED_KNOWN = f"echo 'FAILED {KNOWN} - boom' >&2; exit 1"


class RedBaseKnownRedTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        git(self.d, "init", "-q", "-b", "master")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "seed")
        self.set_gates([("unit", FAILED_KNOWN)])
        self.a = argparse.Namespace(dir=self.d, stage="s1", feature="", dry_run=False, known_red=[KNOWN])

    def set_gates(self, gates):
        cfg = {"gates": [{"name": n, "cmd": c} for n, c in gates]}
        with open(os.path.join(self.d, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def marker(self):
        return os.path.join(self.d, ".work", "s1", PREFLIGHT_MARKER)

    def filed(self):
        """-> (kind, problem, done) of each open entry of the backlog file."""
        return [(e.kind, e.problem, e.done) for e in BacklogStore(os.path.join(self.d, BACKLOG_NOTES_PATH), "proj").entries()]

    def run_block(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            msg = branches.red_base_block(self.a)
        return msg, err.getvalue()

    def test_all_known_red_passes_logs_and_writes_no_marker(self):
        msg, err = self.run_block()
        self.assertEqual(msg, "")
        self.assertIn(KNOWN, err)
        self.assertIn(BACKLOG_NOTES_PATH, err)
        self.assertEqual(self.filed(), [("bug", f"known-red on the base (s1): {KNOWN}; evidence: FAILED {KNOWN}", KNOWN_RED_BACKLOG_DONE)])
        self.assertFalse(os.path.exists(self.marker()))

    def test_second_run_on_the_same_ids_adds_no_second_entry(self):
        self.run_block()
        msg, _err = self.run_block()
        self.assertEqual(msg, "")
        self.assertEqual(len(self.filed()), 1)

    def test_store_error_is_logged_and_the_run_still_passes(self):
        with open(os.path.join(self.d, ".notes"), "w", encoding="utf-8") as f:
            f.write("a file where the notes folder must be")  # the folder cannot be made: a real OSError
        with self.assertLogs(level="WARNING") as logs:
            msg, _err = self.run_block()
        self.assertEqual(msg, "")
        self.assertIn("backlog entry not filed", "".join(logs.output))

    def test_one_id_outside_known_list_blocks(self):
        other = "tests/test_y.py::test_other"
        self.set_gates([("unit", f"echo 'FAILED {KNOWN} - x' >&2; echo 'FAILED {other} - y' >&2; exit 1")])
        msg, _err = self.run_block()
        self.assertIn("gate unit: FAILED", msg)
        self.assertEqual(self.filed(), [])

    def test_crash_gate_without_failed_line_blocks(self):
        self.set_gates([("unit", "echo 'Traceback (most recent call last)' >&2; exit 1")])
        msg, _err = self.run_block()
        self.assertIn("gate unit: FAILED", msg)
        self.assertEqual(self.filed(), [])

    def test_timeout_gate_with_known_failed_line_blocks(self):
        self.set_gates([("unit", f"echo 'FAILED {KNOWN} - x' >&2; exit 124")])
        msg, _err = self.run_block()
        self.assertIn("gate unit: TIMED OUT", msg)
        self.assertEqual(self.filed(), [])

    def test_empty_known_red_blocks(self):
        self.a.known_red = []
        msg, _err = self.run_block()
        self.assertIn("gate unit: FAILED", msg)
        self.assertEqual(self.filed(), [])

    def test_known_id_does_not_match_longer_sibling_name(self):
        self.a.known_red = ["tests/test_a.py::T"]
        self.set_gates([("unit", "echo 'FAILED tests/test_a.py::TX - x' >&2; exit 1")])
        msg, _err = self.run_block()
        self.assertIn("gate unit: FAILED", msg)
        self.assertEqual(self.filed(), [])

    def test_known_id_matches_nested_and_equal_ids(self):
        self.a.known_red = ["tests/test_a.py::T"]
        self.set_gates([("unit", "echo 'FAILED tests/test_a.py::T::test_m - x' >&2; echo 'FAILED tests/test_a.py::T - y' >&2; exit 1")])
        msg, _err = self.run_block()
        self.assertEqual(msg, "")
        self.assertIn("FAILED tests/test_a.py::T::test_m", self.filed()[0][1])

    def test_known_file_path_matches_every_test_in_file(self):
        self.a.known_red = ["tests/test_a.py"]
        self.set_gates([("unit", "echo 'FAILED tests/test_a.py::TX - x' >&2; exit 1")])
        msg, _err = self.run_block()
        self.assertEqual(msg, "")

    def test_known_red_with_green_gate_passes_and_writes_no_marker(self):
        self.set_gates([("green", "true"), ("unit", FAILED_KNOWN)])
        msg, _err = self.run_block()
        self.assertEqual(msg, "")
        self.assertFalse(os.path.exists(self.marker()))
