"""ptest on a mutated module: a test file that checks the module goes red (exit 1) when the module is broken, green when it is intact."""

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest

MODULE = "def merge_wave(a):\n    return 1\n"
MUTANT = "def merge_wave(a):\n    return 2\n"  # the mutation: the value the test pins changes
TEST = "import unittest\nfrom mutant_mod import merge_wave\nclass T(unittest.TestCase):\n    def test_merge_wave(self):\n        self.assertEqual(merge_wave(None), 1)\n"


class PtestMutantRedTest(unittest.TestCase):
    def setUp(self):
        logs = tempfile.TemporaryDirectory()  # failing-file logs go to a temp dir, never into the checkout
        self.addCleanup(logs.cleanup)
        patcher = mock.patch.dict(os.environ, {ptest.ENV_LOG_DIR: logs.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_on(self, module_body):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "mutant_mod.py"), "w", encoding="utf-8") as f:
                f.write(module_body)
            with open(os.path.join(d, "test_mutant_mod.py"), "w", encoding="utf-8") as f:
                f.write(TEST)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ptest.main(["--dir", d, "--jobs", "1", "test_mutant_mod.py"])
        return rc, buf.getvalue()

    def test_same_size_same_second_mutant_is_red(self):
        # the stale-.pyc case: same size, same whole-second mtime as the green run's module
        with tempfile.TemporaryDirectory() as d:
            module, test = os.path.join(d, "mutant_mod.py"), os.path.join(d, "test_mutant_mod.py")
            with open(test, "w", encoding="utf-8") as f:
                f.write(TEST)
            with open(module, "w", encoding="utf-8") as f:
                f.write(MODULE)
            stamp = os.stat(module).st_mtime
            args = ["--dir", d, "--jobs", "1", "test_mutant_mod.py"]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ptest.main(args), 0)
                with open(module, "w", encoding="utf-8") as f:
                    f.write(MUTANT)
                os.utime(module, (stamp, stamp))
                self.assertEqual(ptest.main(args), 1)

    @unittest.skipUnless(importlib.util.find_spec("coverage"), "coverage is not installed for this interpreter")
    def test_coverage_run_is_green(self):
        # --cov wraps the run in `python -m coverage run`; the fresh-pycache option must stay in front of it
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cov_dir:
            for name, body in (("mutant_mod.py", MODULE), ("test_mutant_mod.py", TEST)):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(body)
            ptest.cov_rc(cov_dir)
            _, rc, _, _, tail, _ = ptest.run_file(d, "test_mutant_mod.py", cov_dir)
        self.assertEqual(rc, 0, tail)

    def test_intact_module_is_green(self):
        rc, out = self.run_on(MODULE)
        self.assertEqual(rc, 0, out)

    def test_mutated_module_is_red(self):
        rc, out = self.run_on(MUTANT)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL test_mutant_mod.py", out)
