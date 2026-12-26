"""The nits store: the nit and inherited findings of one review report, one JSON file per report in the feature's nits folder."""

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, nits_store, steps_review
from pipeline.configuration import EV_DISPATCH, EV_REPORT, MODEL_HAIKU, NITS_DIR, ORCH_LOG, WORK_DIR
from pipeline.configuration.verdicts import FAIL, PASS
from tests.support.tmpdirs import tracked_mkdtemp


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


STAGE = "s"
TASK = "t1"
NIT_FINDING = {"severity": "nit", "file": "a.py", "line": 3, "text": "rename x"}


def _report_text(verdict, findings):
    counts = {"wrong": 0, "risky": 0, "nit": len(findings)}
    block = {"verdict": verdict, "counts": counts, "findings": findings}
    return f"VERDICT: {verdict}\nwrong 0, risky 0, nit {len(findings)}\n```json status\n{json.dumps(block)}\n```\nREPORT r1\n"


class ReviewReportNitsFlow(unittest.TestCase):
    """The real orch flow: cli_orch.cmd_report reads a reviewer report file and stores its nit items as one nits file."""

    def setUp(self):
        self.dir = tracked_mkdtemp()
        self.log = Path(self.dir, WORK_DIR, STAGE, ORCH_LOG)
        self.log.parent.mkdir(parents=True)
        for rid in ("r1", "r2"):
            self._dispatch(rid)

    def _dispatch(self, rid):
        event = {"ev": EV_DISPATCH, "id": rid, "task": TASK, "role": "reviewer", "agent": "reviewer", "model": MODEL_HAIKU}
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def _report(self, rid, text):
        """Runs cmd_report on TEXT; -> the report events of the log."""
        args = types.SimpleNamespace(dir=self.dir, stage=STAGE, id=rid, text=text, replace=False, override=False)
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(args)
        events = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        return [e for e in events if e["ev"] == EV_REPORT]

    def test_fail_report_with_nit_writes_one_nits_file(self):
        self._report("r1", _report_text(FAIL, [NIT_FINDING]))
        found = nits_store.read_nits(self.dir, STAGE)
        self.assertEqual([item["text"] for _, item in found], ["rename x"])
        self.assertEqual(os.listdir(nits_store.nits_folder(self.dir, STAGE)), ["s-r1.json"])

    def test_pass_report_with_nit_writes_its_nits_file(self):
        events = self._report("r1", _report_text(PASS, [NIT_FINDING]))
        self.assertEqual(events[-1]["verdict"], PASS)
        self.assertEqual([item["text"] for _, item in nits_store.read_nits(self.dir, STAGE)], ["rename x"])

    def test_store_write_error_is_logged_with_path_and_asks_main(self):
        folder = nits_store.nits_folder(self.dir, STAGE)
        Path(folder).write_text("not a folder", encoding="utf-8")  # a file where the nits folder must be: the write fails
        with self.assertLogs("pipeline.nits_store", level="ERROR") as logs:
            events = self._report("r1", _report_text(FAIL, [NIT_FINDING]))
        self.assertIn("r1", logs.output[0])
        self.assertIn(folder, logs.output[0])
        last = events[-1]
        self.assertIn(folder, last[nits_store.NITS_ERROR_KEY])
        ask = steps_review.nits_ask(types.SimpleNamespace(dir=self.dir, stage=STAGE), {"id": TASK}, last)
        assert ask is not None  # narrows the dict | None return for mypy
        self.assertEqual(ask["action"], "ask_main")
        self.assertIn("r1", ask["message"])


if __name__ == "__main__":
    unittest.main()
