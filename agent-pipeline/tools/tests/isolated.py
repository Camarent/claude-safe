"""Run a test with an empty temp dir as cwd, so code that reads ./pipeline.json never sees the caller's repo, and with the hook guards reported present, so a wave preflight never depends on the host PATH (CI has no cs-*-guard)."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from pipeline import preflight


def isolate_cwd(case: unittest.TestCase) -> str:
    """chdir into a fresh empty dir until the test ends; -> that dir."""
    guards = mock.patch.object(preflight, "_guard_problem", return_value=None)
    guards.start()
    case.addCleanup(guards.stop)
    old = os.getcwd()
    d = tempfile.mkdtemp(prefix="isolated-cwd-")
    os.chdir(d)

    def restore():
        os.chdir(old)
        shutil.rmtree(d, ignore_errors=True)

    case.addCleanup(restore)
    return d
