"""`cs-plan phase --name`: one leading NN- is stripped before the command adds its own; a second run is refused and makes no folder."""

import argparse
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from pipeline import plan_files as pf
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp


class PhasePrefixTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "big goal")[0], 0)

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def phase(self, name):
        return self.p("phase", "--feature", "f", "--name", name, "--goal", "g", "--done-when", "true", "--paths", "src/x")

    def names(self):
        return [x["dir"] for x in pf.read_phases(argparse.Namespace(dir=self.d, feature="f"))]

    def test_name_with_leading_prefix_keeps_one_prefix(self):
        rc, _, _ = self.phase("01-x")
        self.assertEqual(rc, 0)
        self.assertEqual(self.names(), ["01-x"])
        self.assertTrue(os.path.isdir(f"{self.d}/.work/f/phases/01-x"))
        self.assertFalse(os.path.exists(f"{self.d}/.work/f/phases/01-01-x"))

    def test_second_run_with_the_same_name_is_refused_and_makes_no_folder(self):
        self.assertEqual(self.phase("01-x")[0], 0)
        rc, _, err = self.phase("01-x")
        self.assertEqual(rc, 2)
        self.assertIn("phase 01-x exists", err)
        self.assertEqual(sorted(os.listdir(f"{self.d}/.work/f/phases")), ["01-x"])

    def test_name_that_only_looks_like_a_prefix_keeps_its_text(self):
        rc, _, _ = self.phase("3d-model")
        self.assertEqual(rc, 0)
        self.assertEqual(self.names(), ["01-3d-model"])
