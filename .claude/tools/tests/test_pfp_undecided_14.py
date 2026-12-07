import unittest
from pathlib import Path

from test_per_file_pass import check_fragment

BATCH = Path(__file__).resolve().parents[3] / "docs" / "inventory" / "test-pass"


class PerFilePassBatch14Test(unittest.TestCase):
    def test_batch_14_fragment_decides_every_file(self):
        self.assertEqual(check_fragment("14", (BATCH / "batch-14.md").read_text(encoding="utf-8"), (BATCH / "batches.md").read_text(encoding="utf-8")), [])
