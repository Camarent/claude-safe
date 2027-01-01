"""Swallowed errors in localmodel localdev: each FIX logs one `swallowed` stderr line and keeps its fallback.

Old code swallowed these silently, so each test fails there (no `swallowed in ...` line on stderr).
"""

import contextlib
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import localdev_pack
from tests.support.tmpdirs import tracked_mkdtemp


class IdentifierHitsSwallowTest(unittest.TestCase):
    def test_rg_failure_logs_and_gives_no_hits(self):
        root = tracked_mkdtemp()
        err = io.StringIO()
        with mock.patch.object(localdev_pack.subprocess, "run", side_effect=OSError("rg missing")), contextlib.redirect_stderr(err):
            hits = localdev_pack.identifier_hits(root, "change alpha_handler")
        self.assertEqual(hits, [])
        self.assertIn("swallowed in localdev.identifier_hits rg: OSError: rg missing", err.getvalue())

    def test_unreadable_hit_file_logs_and_skips_only_that_hit(self):
        root = tracked_mkdtemp()
        rg_out = subprocess.CompletedProcess(args=[], returncode=0, stdout=f"{os.path.join(root, 'ghost.py')}:3:alpha_handler\n", stderr="")
        err = io.StringIO()
        with mock.patch.object(localdev_pack.subprocess, "run", return_value=rg_out), contextlib.redirect_stderr(err):
            hits = localdev_pack.identifier_hits(root, "change alpha_handler")
        self.assertEqual(hits, [])
        self.assertIn("swallowed in localdev.identifier_hits read: FileNotFoundError", err.getvalue())


if __name__ == "__main__":
    unittest.main()
