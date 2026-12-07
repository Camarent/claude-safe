"""Batch 13 of the per-file test pass: the fragment must exist and decide every file of the batch."""

import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class Batch13DecidedTest(unittest.TestCase):
    def test_batch_13_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-13.md"
        self.assertTrue(fragment.is_file(), "batch-13.md is missing")
        self.assertEqual(check_fragment("13", fragment.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8")), [])
