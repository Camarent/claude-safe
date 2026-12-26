"""The nits store: the nit and inherited findings of one review report, one JSON file per report in the feature's nits folder."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import nits_store
from pipeline.configuration import NITS_DIR, WORK_DIR


def _finding(severity, text, area=None):
    item = {"severity": severity, "file": "a.py", "line": 3, "text": text}
    if area:
        item["area"] = area
    return item


class NitsStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def _folder(self, feature):
        return os.path.join(self.root, WORK_DIR, feature, NITS_DIR)

    def test_write_keeps_nit_and_inherited_items_with_area(self):
        findings = [
            _finding("nit", "rename x", area="security"),
            _finding("wrong", "bug"),
            _finding("inherited", "old debt"),
        ]
        path = nits_store.write_nits(self.root, "feat", "a1", findings)
        self.assertEqual(path, os.path.join(self._folder("feat"), "feat-a1.json"))
        assert path is not None  # narrows the str | None return for mypy
        with open(path, encoding="utf-8") as f:
            items = json.load(f)
        self.assertEqual([i["text"] for i in items], ["rename x", "old debt"])
        self.assertEqual(items[0]["area"], "security")

    def test_stage_with_phase_uses_feature_folder_and_phase_name(self):
        path = nits_store.write_nits(self.root, "feat/phases/01-x", "a1", [_finding("nit", "n")])
        self.assertEqual(path, os.path.join(self._folder("feat"), "01-x-a1.json"))

    def test_plain_stage_is_its_own_feature(self):
        path = nits_store.write_nits(self.root, "solo", "a1", [_finding("nit", "n")])
        self.assertEqual(path, os.path.join(self._folder("solo"), "solo-a1.json"))

    def test_two_reports_and_same_id_in_two_phases_lose_no_item(self):
        nits_store.write_nits(self.root, "feat/phases/01-x", "a1", [_finding("nit", "one")])
        nits_store.write_nits(self.root, "feat/phases/02-y", "a1", [_finding("nit", "two")])
        nits_store.write_nits(self.root, "feat/phases/01-x", "a2", [_finding("nit", "three")])
        found = nits_store.read_nits(self.root, "feat")
        self.assertEqual(sorted(item["text"] for _, item in found), ["one", "three", "two"])

    def test_rewriting_same_report_overwrites_its_file(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "old")])
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "new")])
        assert path is not None  # narrows the str | None return for mypy
        with open(path, encoding="utf-8") as f:
            self.assertEqual([i["text"] for i in json.load(f)], ["new"])
        self.assertEqual(len(os.listdir(self._folder("feat"))), 1)

    def test_read_returns_items_with_stable_ids(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "p"), _finding("inherited", "q")])
        nits_store.write_nits(self.root, "feat", "a2", [_finding("nit", "r")])
        found = nits_store.read_nits(self.root, "feat")
        self.assertEqual(
            [(item_id, item["text"]) for item_id, item in found],
            [("feat-a1#0", "p"), ("feat-a1#1", "q"), ("feat-a2#0", "r")],
        )

    def test_corrupt_file_raises_error_naming_it(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "p")])
        bad = os.path.join(self._folder("feat"), "feat-a9.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(nits_store.NitsError) as ctx:
            nits_store.read_nits(self.root, "feat")
        self.assertIn("feat-a9.json", str(ctx.exception))

    def test_non_utf8_file_raises_error_naming_it(self):
        folder = self._folder("feat")
        os.makedirs(folder)
        bad = os.path.join(folder, "feat-a9.json")
        with open(bad, "wb") as f:
            f.write(b"\xff\xfe\x00junk")
        with self.assertRaises(nits_store.NitsError) as ctx:
            nits_store.read_nits(self.root, "feat")
        self.assertIn("feat-a9.json", str(ctx.exception))

    def test_report_without_nit_or_inherited_item_writes_no_file(self):
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("wrong", "bug")])
        self.assertIsNone(path)
        self.assertFalse(os.path.exists(self._folder("feat")))

    def test_rewrite_without_nit_or_inherited_item_removes_earlier_file(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "old")])
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("wrong", "bug")])
        self.assertIsNone(path)
        self.assertEqual(nits_store.read_nits(self.root, "feat"), [])

    def test_failed_replace_leaves_old_file_and_no_temp_file(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "old")])
        with mock.patch("pipeline.util.os.replace", autospec=True, side_effect=OSError("boom")), self.assertRaises(OSError):
            nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "new")])
        found = nits_store.read_nits(self.root, "feat")
        self.assertEqual([item["text"] for _, item in found], ["old"])
        self.assertEqual(os.listdir(self._folder("feat")), ["feat-a1.json"])

    def test_folder_name_is_configuration_constant(self):
        self.assertEqual(NITS_DIR, "nits")


if __name__ == "__main__":
    unittest.main()
