import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INV = ROOT / "docs/inventory/test-pass"


class Undecided12Test(unittest.TestCase):
    def test_batch_12_fragment_complete(self):
        check = importlib.import_module("test_per_file_pass").check_fragment
        self.assertEqual(check("12", (INV / "batch-12.md").read_text("utf-8"), (INV / "batches.md").read_text("utf-8")), [])
