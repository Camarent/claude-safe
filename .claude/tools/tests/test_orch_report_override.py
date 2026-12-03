"""orch report --override --text records the lead's verdict for a reviewer report (FAIL replayed then overridden to PASS) without re-parsing the report file."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch
from pipeline.configuration import EV_DISPATCH, EV_REPORT, MODEL_HAIKU, ORCH_LOG
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
TASK = "task-1"
ID = "r1"
FAIL_BODY = "VERDICT: FAIL\nwrong: a.py:3 misses the empty-list case\n"
OVERRIDE_TEXT = "PASS lead checked a.py:3 by hand, the empty-list case is covered\n"


class ReportOverrideTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.work = Path(self.d, ".work", STAGE)
        self.work.mkdir(parents=True)
        self.log = self.work / ORCH_LOG
        self.log.write_text(
            json.dumps({"ev": EV_DISPATCH, "id": ID, "task": TASK, "role": "reviewer", "agent": "reviewer", "model": MODEL_HAIKU}) + "\n",
            encoding="utf-8",
        )
        self.report = self.work / "reports" / f"report-{ID}.md"

    def args(self, text=None, override=False):
        return SimpleNamespace(dir=self.d, stage=STAGE, id=ID, text=text, replace=False, override=override)

    def run_report(self, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(self.args(**kw))
        evs = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        return evs

    def reports(self, evs):
        return [e for e in evs if e["ev"] == EV_REPORT]

    def test_override_moves_fail_report_to_pass(self):
        evs = self.run_report(text=FAIL_BODY)
        self.assertEqual(self.reports(evs)[-1]["verdict"], "FAIL")
        evs = self.run_report(text=OVERRIDE_TEXT, override=True)
        self.assertEqual(self.reports(evs)[-1]["verdict"], "PASS")
        self.assertTrue(self.report.read_text(encoding="utf-8").startswith(FAIL_BODY))
        self.assertIn(OVERRIDE_TEXT.strip(), self.report.read_text(encoding="utf-8"))

    def test_override_logs_override_event_and_no_retry(self):
        self.run_report(text=FAIL_BODY)
        evs = self.run_report(text=OVERRIDE_TEXT, override=True)
        overrides = [e for e in evs if e["ev"] == "override"]
        self.assertEqual(len(overrides), 1)
        self.assertEqual(overrides[0]["verdict"], "PASS")
        self.assertFalse([e for e in evs if e["ev"] == "retry"])

    def test_override_needs_verdict_word(self):
        self.run_report(text=FAIL_BODY)
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(self.args(text="looks fine to me", override=True))
        self.assertEqual(self.report.read_text(encoding="utf-8"), FAIL_BODY)

    def test_override_rejected_for_non_reviewer(self):
        dev_log = self.log.read_text(encoding="utf-8").replace('"role": "reviewer"', '"role": "dev"').replace('"agent": "reviewer"', '"agent": "dev"')
        self.log.write_text(dev_log, encoding="utf-8")
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(self.args(text=OVERRIDE_TEXT, override=True))
        self.assertFalse(self.report.exists() and self.report.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
