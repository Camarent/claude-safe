"""plan_check_task.check_test_globs: a Test: line that uses a `$(...)` command substitution (the documented `bash -c 'eval "$(scripts/dev/pg.sh env)" && ...'` form) names no test path from inside the substitution."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
TEST_FILE = "tests/test_a.py"  # the real test file the Test line runs
MISSING_FILE = "tests/missing_a.py"  # a test path that exists nowhere: the decoy
RUNNER = "scripts/dev.sh"  # the project's test runner script
PG_SCRIPT = "scripts/dev/pg.sh"  # a script run inside a `$(...)` substitution
UNSPACED = f"cs-qrun -- bash -c 'eval \"$({PG_SCRIPT} env)\" && {RUNNER} ptest {TEST_FILE}'"
SPACED = f"cs-qrun -- bash -c 'eval \"$( {PG_SCRIPT} env )\" && {RUNNER} ptest {TEST_FILE}'"


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = os.path.join(td.name, ".work", "s")
        self.repo = os.path.join(td.name, "repo")
        os.makedirs(self.d)
        for rel in (TEST_FILE, RUNNER, PG_SCRIPT):
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n")

    def check(self, test_line):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(f"Predicted paths: a.py\nTest: {test_line}\n")
        return plan_check_task.check_test_globs(self.d, TID, self.repo)

    def test_unspaced_substitution_form_names_no_missing_path(self):
        self.assertEqual(self.check(UNSPACED), [])

    def test_spaced_substitution_form_names_no_missing_path(self):
        self.assertEqual(self.check(SPACED), [])

    def test_missing_test_path_in_substitution_form_still_fails(self):
        got = self.check(f"cs-qrun -- bash -c 'eval \"$({PG_SCRIPT} env)\" && {RUNNER} ptest {MISSING_FILE}'")
        self.assertEqual(len(got), 1, got)
        self.assertIn(MISSING_FILE, got[0])
