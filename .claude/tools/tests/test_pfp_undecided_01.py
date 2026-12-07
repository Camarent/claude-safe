import importlib
import unittest

tfp = importlib.import_module("test_per_file_pass")
check_fragment = tfp.check_fragment
FRAGMENT = tfp.REPO_ROOT / "docs" / "inventory" / "test-pass" / "batch-01.md"


class BatchOneFragmentTest(unittest.TestCase):
    def test_batch_01_fragment_decides_every_file(self):
        text = FRAGMENT.read_text(encoding="utf-8")
        self.assertEqual(check_fragment("01", text, tfp.MANIFEST.read_text(encoding="utf-8")), [])
