"""ptest on a mutated module: a test file that checks the module goes red (exit 1) when the module is broken, green when it is intact."""

import contextlib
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

    def test_intact_module_is_green(self):
        rc, out = self.run_on(MODULE)
        self.assertEqual(rc, 0, out)

    def test_mutated_module_is_red(self):
        rc, out = self.run_on(MUTANT)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL test_mutant_mod.py", out)
