"""Per-file pass batch 17: the fragment exists and every file of the batch has a verdict."""

import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class BatchSeventeenDecidedTest(unittest.TestCase):
    def test_batch_17_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-17.md"
        text = fragment.read_text(encoding="utf-8") if fragment.is_file() else ""
        self.assertEqual(check_fragment("17", text, MANIFEST.read_text(encoding="utf-8")), [])
