import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class PerFilePassBatch05Test(unittest.TestCase):
    def test_batch_05_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-05.md"
        self.assertTrue(fragment.exists(), "batch-05.md is missing")
        problems = check_fragment("05", fragment.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
