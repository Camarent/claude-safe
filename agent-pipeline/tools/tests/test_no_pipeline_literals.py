"""no_pipeline_literals: a seeded branch-name string or bare timeout outside configuration fails; the settings home, docstrings, named constants and
baselined hits pass; a baseline line whose hit is gone fails.

Each test builds a small pipeline tree in a temp folder (the scan folder `pipeline`, with a `configuration` folder beside its modules)."""

import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import no_pipeline_literals
from pipeline.configuration import NO_LIT_RULE, NO_LIT_SCAN, RUFF_BASELINE_DIR, RUFF_BASELINE_EXT

SEEDED = "def push(repo):\n    return repo.run('git', 'push', 'origin', 'master')\n"
CLEAN = "def push(repo):\n    return repo.run('git', 'push', 'origin', BRANCH)\n"
SEEDED_TIMEOUT = "import subprocess\n\n\ndef run(cmd):\n    return subprocess.run(cmd, timeout=30)\n"
SEEDED_SLEEP = "import time\n\n\ndef wait():\n    time.sleep(2)\n"
NAMED_SLEEP = "import time\n\n\ndef wait(pause):\n    time.sleep(pause)\n"
DOCSTRING = 'def push(repo):\n    """Push to master, the default branch."""\n    return repo\n'
SCOPED = "class Repo:\n    default = 'master'\n\n\nasync def push(repo):\n    return repo.run('master')\n"
MODULE_FILE = "mod.py"


class NoPipelineLiteralsTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        self.scan_dir = os.path.join(self.d, NO_LIT_SCAN)
        os.makedirs(self.scan_dir)
        self.src = os.path.join(self.scan_dir, MODULE_FILE)
        self.baseline = os.path.join(self.d, RUFF_BASELINE_DIR, NO_LIT_RULE + RUFF_BASELINE_EXT)

    def put(self, text, folder=None):
        target = os.path.join(folder or self.scan_dir, MODULE_FILE)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = no_pipeline_literals.main(["--dir", self.d, *args])
        return code, out.getvalue()

    def test_hit_is_keyed_to_its_enclosing_class_or_async_function(self):
        self.put(SCOPED)
        hits = no_pipeline_literals.find_hits(self.d, NO_LIT_SCAN, ["master"])
        rel = f"{NO_LIT_SCAN}/{MODULE_FILE}"
        self.assertEqual(sorted(hits), [no_pipeline_literals.baseline_diff.hit_line(NO_LIT_RULE, rel, symbol) for symbol in ("Repo", "push")])

    def test_seeded_branch_name_fails(self):
        self.put(SEEDED)
        code, out = self.run_main("--check")
        self.assertEqual(code, 1)
        self.assertIn("not in baseline", out)

    def test_branch_name_inside_configuration_passes(self):
        self.put(SEEDED, folder=os.path.join(self.scan_dir, "configuration"))
        code, _out = self.run_main("--check")
        self.assertEqual(code, 0)

    def test_clean_code_passes(self):
        self.put(CLEAN)
        code, _out = self.run_main("--check")
        self.assertEqual(code, 0)

    def test_docstring_is_not_a_hit(self):
        self.put(DOCSTRING)
        code, _out = self.run_main("--check")
        self.assertEqual(code, 0)

    def test_seeded_hit_in_baseline_passes(self):
        self.put(SEEDED)
        self.run_main("--write")
        self.assertTrue(os.path.isfile(self.baseline))
        code, _out = self.run_main("--check")
        self.assertEqual(code, 0)

    def test_baseline_line_with_no_hit_fails(self):
        self.put(SEEDED)
        self.run_main("--write")
        self.put(CLEAN)
        code, out = self.run_main("--check")
        self.assertEqual(code, 1)
        self.assertIn("baseline lists a hit that is gone", out)

    def test_bare_timeout_fails(self):
        self.put(SEEDED_TIMEOUT)
        code, _out = self.run_main("--check")
        self.assertEqual(code, 1)

    def test_sleep_with_number_fails(self):
        self.put(SEEDED_SLEEP)
        code, _out = self.run_main("--check")
        self.assertEqual(code, 1)

    def test_sleep_with_named_value_passes(self):
        self.put(NAMED_SLEEP)
        code, _out = self.run_main("--check")
        self.assertEqual(code, 0)

    def test_dry_run_counts_and_writes_nothing(self):
        self.put(SEEDED)
        code, out = self.run_main("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1 baseline lines would change", out)
        self.assertFalse(os.path.exists(self.baseline))
