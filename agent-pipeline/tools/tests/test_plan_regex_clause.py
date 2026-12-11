"""plan_regex_clause: a Test:/Done: grep regex over many paths needs an anchor or -F (decoys: anchored, fixed, one named file)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_regex_clause

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
DOC_GLOB = "docs/*.md"  # a glob over many doc paths
DOC_DIR = "docs/"  # a folder of doc paths
ONE_FILE = "docs/a.md"  # one named doc file


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.repo = td.name
        self.d = os.path.join(self.repo, ".work", "s")
        os.makedirs(self.d)

    def task(self, *lines):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: a.py\n" + "\n".join(lines) + "\n")

    def check(self):
        return plan_regex_clause.check_regex_clause(self.d, TID, self.repo)

    def test_unanchored_regex_over_a_folder_fails(self):
        self.task(f"Done: `grep -rn sync {DOC_DIR}` finds no stale text")
        got = self.check()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("regex-anchor:"))
        self.assertEqual(plan_check.errors_of(got), got)

    def test_unanchored_regex_over_a_doc_glob_fails(self):
        self.task(f"Test: grep -n sync {DOC_GLOB}")
        self.assertEqual(len(self.check()), 1)

    def test_unanchored_regex_over_several_paths_fails(self):
        self.task("Test: grep -l sync docs/a.md docs/b.md")
        self.assertEqual(len(self.check()), 1)

    def test_anchored_regex_passes(self):
        self.task(
            f"Test: grep -rn '^## Sync' {DOC_DIR}",
            f"Test: grep -rn '\\bsync\\b' {DOC_DIR}",
            f"Done: `grep -rn 'docs/a.md:12' {DOC_DIR}` is empty",
        )
        self.assertEqual(self.check(), [])

    def test_fixed_string_passes(self):
        self.task(f"Test: grep -rF sync.py {DOC_DIR}", f"Done: `grep -rnF -e sync {DOC_GLOB}` is empty")
        self.assertEqual(self.check(), [])

    def test_regex_over_one_named_file_passes(self):
        self.task(f"Test: grep -n sync {ONE_FILE}")
        self.assertEqual(self.check(), [])

    def test_no_grep_or_no_path_reads_stdin_passes(self):
        self.task("Test: pytest -q tests/x.py")
        self.assertEqual(self.check(), [])
        self.task("Done: `grep sync` on its own input is fine")
        self.assertEqual(self.check(), [])

    def test_unanchored_regex_in_a_done_line_fails_once_per_clause(self):
        self.task(f"Test: grep -rn '^ok' {DOC_DIR}", f"Done: `grep -rn stale {DOC_DIR}` is empty")
        got = self.check()
        self.assertEqual(len(got), 1)
        self.assertIn("stale", got[0])

    def test_unparseable_quotes_are_skipped(self):
        self.task(f"Test: grep -rn 'sync {DOC_DIR}")
        self.assertEqual(self.check(), [])
