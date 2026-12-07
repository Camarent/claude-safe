import unittest

from test_per_file_pass import FRAGMENT_DIR, MANIFEST, check_fragment


class BatchThreeFragmentTest(unittest.TestCase):
    def test_batch_03_fragment_decides_every_file(self):
        fragment = FRAGMENT_DIR / "batch-03.md"
        self.assertTrue(fragment.exists(), f"{fragment} is missing")
        problems = check_fragment("03", fragment.read_text(encoding="utf-8"), MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])
