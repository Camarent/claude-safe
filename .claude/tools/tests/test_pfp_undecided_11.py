"""Per-file pass guard for batch 11: the fragment must decide every file of the batch."""

import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class BatchElevenDecidedTest(unittest.TestCase):
    def test_batch_11_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-11.md"
        problems = check_fragment("11", fragment.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
