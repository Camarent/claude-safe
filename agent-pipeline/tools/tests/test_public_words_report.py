"""public-words report: records come back in (file, line, word) order and the same on every run; the gate blocks only the stage hit and prints the commit of each hit."""

import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ops_steps
from pipeline import public_words
from tests.support.gitrepo import git

ENV = {"PIPELINE_PUBLIC_FORBIDDEN_WORDS": "sauce"}
# words listed out of order on purpose: a line holding both must come back sorted by word, not by list position
WORDS = ["sauce", "alpha"]


class PublicWordsReportTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        git(self.d, "init", "-q", "-b", "master")

    def _write(self, rel, text):
        with open(os.path.join(self.d, rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def _commit(self, msg):
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", msg)
        return git(self.d, "rev-parse", "HEAD").strip()

    def test_c1_records_are_sorted_by_file_line_word_and_repeat_equal(self):
        # z.md is created before a.md, and line 1 of a.md holds both words
        self._write("z.md", "sauce here\n")
        self._write("a.md", "sauce and alpha\nclean\nalpha again\n")
        self._commit("base")
        first = public_words.records(self.d, WORDS)
        second = public_words.records(self.d, WORDS)
        self.assertEqual(first, second)
        self.assertEqual(
            [(rel, n, w) for rel, n, w, _text in first],
            [("a.md", 1, "alpha"), ("a.md", 1, "sauce"), ("a.md", 3, "alpha"), ("z.md", 1, "sauce")],
        )

    def test_c3_only_the_stage_hit_blocks_and_each_hit_names_its_commit(self):
        self._write("README.md", "the sauce was here before\n")
        base_sha = self._commit("base")
        git(self.d, "checkout", "-q", "-b", "stage")
        self._write("README.md", "the sauce was here before\nthe sauce is new\n")
        self._write("CLAUDE.md", "This repo is public.\n")
        stage_sha = self._commit("stage")
        with unittest.mock.patch.dict(os.environ, ENV):
            ok, lines = ops_steps.public_words_gate(self.d)
        self.assertFalse(ok)
        self.assertEqual(lines[0], f"README.md:2: sauce (commit {stage_sha})")
        self.assertEqual(lines[1], "add to docs/public-words-baseline.txt: README.md\tsauce\tthe sauce is new")
        self.assertIn(f"on base: README.md:1: sauce (commit {base_sha})", lines)


if __name__ == "__main__":
    unittest.main()
