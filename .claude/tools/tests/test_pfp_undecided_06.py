import runpy
import unittest
from pathlib import Path

PFP = runpy.run_path(str(Path(__file__).with_name("test_per_file_pass.py")))  # hygiene forbids importing a test_ module


class Batch06Test(unittest.TestCase):
    def test_batch_06_fragment_decides_every_file(self):
        frag = (PFP["FRAGMENT_DIR"] / "batch-06.md").read_text(encoding="utf-8")
        self.assertEqual(PFP["check_fragment"]("06", frag, PFP["MANIFEST"].read_text(encoding="utf-8")), [])
