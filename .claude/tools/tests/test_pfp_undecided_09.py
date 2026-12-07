import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment

FRAGMENT = FRAGMENT_DIR / "batch-09.md"


class BatchNineFragmentTest(unittest.TestCase):
    def test_batch_09_fragment_decides_every_file(self):
        self.assertTrue(FRAGMENT.exists(), f"{FRAGMENT} is missing")
        problems = check_fragment("09", FRAGMENT.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
