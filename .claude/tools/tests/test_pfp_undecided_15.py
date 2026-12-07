import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class Batch15DecidedTest(unittest.TestCase):
    def test_batch_15_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-15.md"
        self.assertTrue(fragment.exists(), f"{fragment} is missing")
        problems = check_fragment("15", fragment.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
