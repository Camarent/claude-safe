"""red_base_block solo rerun: a red base's FAILED ids run once, alone, through the preflight_solo_rerun command; each id reads as a load flake or a real red; the base stays blocked and no marker is written; no rerun for an empty command, a timeout or an id-less failure. Temp repos and the real gate runner (no model run)."""

import argparse
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check
from pipeline import branches
from pipeline.configuration import PREFLIGHT_MARKER
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

FAILED_AB = "printf 'FAILED tests/t.py::a\\nFAILED tests/t.py::b\\n'; exit 1"


class PreflightSoloRerunTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        git(self.d, "init", "-q", "-b", "master")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "seed")
        self.a = argparse.Namespace(dir=self.d, stage="s1", feature="", dry_run=False)
        self.calls: list = []
        real = final_check.run_all

        def spy(cmds, *args, **kw):
            self.calls.append(list(cmds))
            return real(cmds, *args, **kw)

        patch = mock.patch.object(final_check, "run_all", side_effect=spy)
        patch.start()
        self.addCleanup(patch.stop)

    def set_gate(self, gate_cmd, solo=None):
        cfg = {"gates": [{"name": "unit", "cmd": gate_cmd}]}
        if solo is not None:
            cfg["preflight_solo_rerun"] = solo
        with open(os.path.join(self.d, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def marker(self):
        return os.path.join(self.d, ".work", "s1", PREFLIGHT_MARKER)

    def test_flake_passes_alone_and_base_stays_blocked(self):
        self.set_gate(FAILED_AB, solo="true")
        msg = branches.red_base_block(self.a)
        self.assertIn("tests/t.py::a: passes alone (load flake)", msg)
        self.assertIn("tests/t.py::b: passes alone (load flake)", msg)
        self.assertEqual(msg.splitlines()[-1], "blocked: base is red: unit; fix the base first", msg)
        self.assertFalse(os.path.exists(self.marker()))

    def test_rerun_runs_only_failed_ids_once(self):
        self.set_gate(FAILED_AB, solo='for i in {ids}; do echo "FAILED $i"; done; exit 1')
        msg = branches.red_base_block(self.a)
        self.assertEqual(self.calls[1:], [['for i in tests/t.py::a tests/t.py::b; do echo "FAILED $i"; done; exit 1']])
        self.assertIn("tests/t.py::a: fails alone (real red)", msg)
        self.assertIn("tests/t.py::b: fails alone (real red)", msg)
        self.assertFalse(os.path.exists(self.marker()))

    def test_mixed_verdicts_per_id(self):
        self.set_gate(FAILED_AB, solo="printf 'FAILED tests/t.py::b\\n'; exit 1")
        msg = branches.red_base_block(self.a)
        self.assertIn("tests/t.py::a: passes alone (load flake)", msg)
        self.assertIn("tests/t.py::b: fails alone (real red)", msg)

    def test_empty_template_means_no_rerun(self):
        self.set_gate(FAILED_AB, solo="")
        msg = branches.red_base_block(self.a)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("alone", msg)

    def test_idless_failure_means_no_rerun(self):
        self.set_gate("echo broke; exit 1", solo="true")
        msg = branches.red_base_block(self.a)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("alone", msg)
        self.assertIn("blocked: base is red: unit", msg)

    def test_timeout_means_no_rerun(self):
        self.set_gate("printf 'FAILED tests/t.py::a\\n'; exit 124", solo="true")
        msg = branches.red_base_block(self.a)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("alone", msg)

    def test_crashed_rerun_gives_no_verdict(self):
        self.set_gate("printf 'FAILED tests/t.py::a\\n'; exit 1", solo="echo boom; exit 3")
        msg = branches.red_base_block(self.a)
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("alone", msg)
        self.assertIn("blocked: base is red: unit", msg)


if __name__ == "__main__":
    unittest.main()
