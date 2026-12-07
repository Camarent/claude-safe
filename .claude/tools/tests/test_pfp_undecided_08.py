import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class PerFileBatch08Test(unittest.TestCase):
    def test_batch_08_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-08.md"
        self.assertTrue(fragment.exists(), "write docs/inventory/test-pass/batch-08.md")
        text = fragment.read_text(encoding="utf-8")
        problems = check_fragment("08", text, MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
