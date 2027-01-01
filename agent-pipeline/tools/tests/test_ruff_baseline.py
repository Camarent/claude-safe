"""ruff_baseline: a hit with no baseline fails; after --write it passes; a baseline line for a vanished hit fails; a line shift passes.

Each test seeds a PLR2004 hit (a magic value compare) in a temp tree; the baseline and the pyproject rules list live in that tree too."""

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ruff_baseline
from pipeline.configuration import RUFF_BASELINE_DIR, RUFF_BASELINE_EXT, RUFF_PYPROJECT

SEEDED = "def check(x):\n    return x == 3\n"
CLEAN = "def check(x):\n    return x\n"
SCAN = "tools"


@unittest.skipUnless(importlib.util.find_spec("ruff"), "this python has no ruff: run it with scripts/dev.sh pytest")
class RuffBaselineTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        os.makedirs(os.path.join(self.d, SCAN))
        self.src = os.path.join(self.d, SCAN, "mod.py")
        self.put(SEEDED)
        self.baseline = os.path.join(self.d, RUFF_BASELINE_DIR, "PLR2004" + RUFF_BASELINE_EXT)

    def put(self, text):
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ruff_baseline.main(["--dir", self.d, "--scan", SCAN, *args])
        return code, out.getvalue()

    def test_hit_without_baseline_fails(self):
        code, out = self.run_main("--check", "--rules", "PLR2004")
        self.assertEqual(code, 1)
        self.assertIn("not in baseline", out)

    def test_write_then_check_passes(self):
        self.run_main("--write", "--rules", "PLR2004")
        self.assertTrue(os.path.isfile(self.baseline))
        code, _out = self.run_main("--check", "--rules", "PLR2004")
        self.assertEqual(code, 0)

    def test_vanished_hit_fails(self):
        self.run_main("--write", "--rules", "PLR2004")
        self.put(CLEAN)
        code, out = self.run_main("--check", "--rules", "PLR2004")
        self.assertEqual(code, 1)
        self.assertIn("baseline lists a hit that is gone", out)

    def test_line_shift_passes(self):
        self.run_main("--write", "--rules", "PLR2004")
        self.put("\n\n" + SEEDED)
        code, _out = self.run_main("--check", "--rules", "PLR2004")
        self.assertEqual(code, 0)

    def test_dry_run_counts_and_writes_nothing(self):
        code, out = self.run_main("--dry-run", "--rules", "PLR2004")
        self.assertEqual(code, 0)
        self.assertIn("PLR2004: 1 baseline lines would change", out)
        self.assertFalse(os.path.exists(self.baseline))

    def test_family_prefix_matches_by_startswith(self):
        self.run_main("--write", "--rules", "PLR")
        self.assertTrue(os.path.isfile(self.baseline))

    def test_empty_pyproject_rules_exit_zero(self):
        with open(os.path.join(self.d, RUFF_PYPROJECT), "w", encoding="utf-8") as fh:
            fh.write("[tool.ruff_baseline]\nrules = []\n")
        code, _out = self.run_main("--check")
        self.assertEqual(code, 0)

    def test_pyproject_rules_are_checked(self):
        with open(os.path.join(self.d, RUFF_PYPROJECT), "w", encoding="utf-8") as fh:
            fh.write('[tool.ruff_baseline]\nrules = ["PLR2004"]\n')
        code, _out = self.run_main("--check")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
