import importlib
import unittest
from pathlib import Path

check_fragment = importlib.import_module("test_per_file_pass").check_fragment
DIR = Path(__file__).resolve().parents[3] / "docs" / "inventory" / "test-pass"


class Undecided04Test(unittest.TestCase):
    def test_batch_04_fully_decided(self):
        self.assertEqual(check_fragment("04", (DIR / "batch-04.md").read_text(encoding="utf-8"), (DIR / "batches.md").read_text(encoding="utf-8")), [])
