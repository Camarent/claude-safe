"""A qrun command writes its coverage data into its own TMPDIR, never into the cwd or the main checkout."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ptest
import qrun
from tests.support.tmpdirs import tracked_tmpdir


class CoverageFileTest(unittest.TestCase):
    def test_child_coverage_file_lives_in_the_command_tmpdir(self):
        log = os.path.join(tracked_tmpdir().name, "log")
        probe = "import os,sys; sys.stdout.write(os.environ['TMPDIR'] + '\\n' + os.environ['COVERAGE_FILE'])"
        out, rc = qrun._run([sys.executable, "-c", probe], log)
        self.assertEqual(rc, 0)
        tmpdir, coverage_file = out[0], out[1]
        self.assertEqual(os.path.dirname(coverage_file), tmpdir)
        self.assertEqual(os.path.basename(coverage_file), ".coverage")


class PtestCovEnvTest(unittest.TestCase):
    def test_cov_child_pins_coverage_file_over_the_inherited_env(self):
        # qrun exports COVERAGE_FILE for its own per-command scratch; a ptest --cov child must still write its data into the ptest cov dir
        seen = {}

        class FakePopen:
            pid = 2**31 - 2  # no session has this id: nothing is found as leaked

            def __init__(self, cmd, **kwargs):
                seen.update(kwargs["env"])

            def wait(self):
                return 0

        cov_dir = tracked_tmpdir().name
        with mock.patch.dict(os.environ, {"COVERAGE_FILE": "/decoy/.coverage"}), mock.patch.object(ptest.subprocess, "Popen", FakePopen):
            _, rc, _, _, _, _ = ptest.run_file(cov_dir, "test_ok.py", cov_dir)
        self.assertEqual(rc, 0)
        self.assertEqual(seen["COVERAGE_FILE"], os.path.join(cov_dir, ".coverage"))


if __name__ == "__main__":
    unittest.main()
