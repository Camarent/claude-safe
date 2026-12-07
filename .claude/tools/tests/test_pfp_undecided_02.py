import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment

FRAGMENT = FRAGMENT_DIR / "batch-02.md"


class BatchTwoFragmentTest(unittest.TestCase):
    def test_batch_02_fragment_decides_every_file(self):
        self.assertTrue(FRAGMENT.is_file(), f"{FRAGMENT} is missing")
        problems = check_fragment("02", FRAGMENT.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
