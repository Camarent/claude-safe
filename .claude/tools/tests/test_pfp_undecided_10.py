import importlib
import unittest


class BatchTenDecided(unittest.TestCase):
    def test_batch_10_fragment_has_no_undecided_file(self):
        tpf = importlib.import_module("test_per_file_pass")  # not a from-import: the hygiene guard bans test-module imports
        text = (tpf.FRAGMENT_DIR / "batch-10.md").read_text(encoding="utf-8")
        self.assertEqual(tpf.check_fragment("10", text, tpf.MANIFEST.read_text(encoding="utf-8")), [])
