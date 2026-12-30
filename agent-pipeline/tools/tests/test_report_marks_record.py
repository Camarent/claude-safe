"""Report marks on the report event: cmd_report stores them, and the retry route (plan_gap_report) reads the stored marks, not the report file."""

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
from pipeline.cli_orch_retry import plan_gap_report
from pipeline.configuration import DEV, EV_DISPATCH, EV_REPORT, MODEL_HAIKU, ORCH_LOG
from pipeline.configuration.status_marks import EVENT_MARKS_KEY, MARK_PLAN_ERROR, MARK_PLAN_GAP, MARK_SOURCE, SOURCE_BLOCK, SOURCE_TEXT
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
TASK = "task-1"
OTHER = "task-2"
GAP = "ESCALATE: PLAN GAP: missing: src/x.py is created by no task"


def _block(**fields) -> str:
    """A report tail holding one status block with FIELDS."""
    return "\n```json status\n" + json.dumps(fields) + "\n```\n"


class ReportMarksRecordTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.work = Path(self.d, ".work", STAGE)
        self.work.mkdir(parents=True)
        self.log = self.work / ORCH_LOG

    def _append(self, ev):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")

    def dispatch(self, rid, task=TASK):
        self._append({"ev": EV_DISPATCH, "id": rid, "task": task, "role": DEV, "agent": DEV, "model": MODEL_HAIKU})

    def report(self, rid, text):
        args = SimpleNamespace(dir=self.d, stage=STAGE, id=rid, text=text, replace=False, override=False)
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(args)
        return self.report_event(rid)

    def report_event(self, rid):
        evs = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        return [e for e in evs if e["ev"] == EV_REPORT and e["id"] == rid][-1]

    def route(self, task=TASK):
        return plan_gap_report(SimpleNamespace(step=task), str(self.log))

    def test_block_marks_are_stored(self):
        self.dispatch("a1")
        ev = self.report("a1", "VERDICT: BLOCKED\nPLAN-ERROR: from text\n" + _block(verdict="BLOCKED", plan_error="from block"))
        self.assertEqual(ev[EVENT_MARKS_KEY][MARK_PLAN_ERROR], "from block")
        self.assertEqual(ev[EVENT_MARKS_KEY][MARK_SOURCE], SOURCE_BLOCK)

    def test_report_without_block_stores_text_marks(self):
        self.dispatch("a1")
        ev = self.report("a1", "VERDICT: BLOCKED\nPLAN-ERROR: fix task 2\n")
        self.assertEqual(ev[EVENT_MARKS_KEY][MARK_SOURCE], SOURCE_TEXT)
        self.assertEqual(ev[EVENT_MARKS_KEY][MARK_PLAN_ERROR], "fix task 2")

    def test_retry_route_takes_stored_plan_gap_after_file_changes(self):  # fails on the old code: it read the file text
        self.dispatch("a1")
        ev = self.report("a1", f"VERDICT: ESCALATE\n{GAP}\n")
        self.assertEqual(ev[EVENT_MARKS_KEY][MARK_PLAN_GAP]["cause"], "missing")
        Path(ev["file"]).write_text("VERDICT: ESCALATE\nno gap line now\n", encoding="utf-8")
        self.assertEqual(self.route(), ev["file"])

    def test_event_without_marks_keeps_text_reading(self):
        self.dispatch("a1")
        path = self.work / "reports" / "report-a1.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"VERDICT: ESCALATE\n{GAP}\n", encoding="utf-8")
        self._append({"ev": EV_REPORT, "id": "a1", "task": TASK, "role": DEV, "verdict": "ESCALATE", "file": str(path)})
        self.assertEqual(self.route(), str(path))
        path.write_text("VERDICT: ESCALATE\nplain\n", encoding="utf-8")
        self.assertEqual(self.route(), "")

    def test_replan_rewrites_keep_the_route(self):
        self.dispatch("a1")
        ev = self.report("a1", f"VERDICT: ESCALATE\n{GAP}\n")
        (self.work / "TASKS.md").write_text("# rewritten after the report\n", encoding="utf-8")
        (self.work / f"{TASK}.md").write_text("new task text\n", encoding="utf-8")
        self.assertEqual(self.route(), ev["file"])

    def test_second_report_after_retry_uses_its_own_marks(self):
        self.dispatch("a1")
        self.report("a1", f"VERDICT: ESCALATE\n{GAP}\n")
        self.dispatch("a2")
        self.report("a2", "VERDICT: DONE\nall green\n")
        self.assertEqual(self.route(), "")

    def test_reordered_waves_keep_each_task_route(self):
        self.dispatch("a1", TASK)
        ev_a = self.report("a1", f"VERDICT: ESCALATE\n{GAP}\n")
        self.dispatch("b1", OTHER)
        self.report("b1", "VERDICT: DONE\nall green\n")
        self.assertEqual(self.route(TASK), ev_a["file"])
        self.assertEqual(self.route(OTHER), "")


if __name__ == "__main__":
    unittest.main()
