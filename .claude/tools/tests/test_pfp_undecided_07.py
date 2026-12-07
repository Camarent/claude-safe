"""Per-file pass batch 07: the fragment exists and every file of the batch has a decided row."""

import runpy
import unittest
from pathlib import Path


class BatchSevenDecidedTest(unittest.TestCase):
    def test_batch_07_fragment_decides_every_file(self):
        here = Path(__file__).resolve()
        guard = runpy.run_path(str(here.with_name("test_per_file_pass.py")))
        fragment = guard["FRAGMENT_DIR"] / "batch-07.md"
        self.assertTrue(fragment.is_file(), f"missing {fragment}")
        manifest = guard["MANIFEST"].read_text(encoding="utf-8")
        self.assertEqual(guard["check_fragment"]("07", fragment.read_text(encoding="utf-8"), manifest), [])
