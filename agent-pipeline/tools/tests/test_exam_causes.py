"""Where a fault of an examiner comes from: the optional field of a finding, its place in the report event, and the numbers."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.configuration.entry_flow import EXAM_CAUSES, EXAM_CAUSES_EVENT_KEY
from pipeline.examiner import examination_fault, finding_causes
from retro import exam_finding_numbers, run_numbers, run_numbers_table
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, EntryStage, report

LOOK = "audit-exam-L7"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class CauseTest(unittest.TestCase):
    def test_a_missing_or_wrong_cause_is_unknown_and_never_refused(self):
        findings = [
            {**FAULT, "cause": "From the fix round"},
            {**FAULT, "id": "E2"},
            {**FAULT, "id": "E3", "cause": "bad luck"},
            {**FAULT, "id": "", "cause": 3},
        ]
        self.assertEqual(examination_fault({"status": "partly met", "unchecked": [], "findings": findings}), "")
        self.assertEqual(
            finding_causes(report("partly met", *findings, word="FIXES")), {"E1": "from the fix round", "E2": "unknown", "E3": "unknown", "#4": "unknown"}
        )
        self.assertEqual(finding_causes("no block"), {})

    def test_a_carried_finding_counts_once_with_its_first_known_cause(self):
        def event(task, **causes):
            return {"ev": "report", "id": "a1", "role": "examiner", "verdict": "FIXES", "t": 1, "task": task, EXAM_CAUSES_EVENT_KEY: causes}

        events = [
            event(LOOK, E1="unknown", E2="task text"),
            event(LOOK + "-2", E1="beyond the entry text", E2="entry text", E3="from the fix round"),
            event("audit-exam-L8", E1="unknown"),
            {"ev": "report", "task": "task-1"},
        ]
        self.assertEqual(exam_finding_numbers.numbers(events), {"task text": 1, "beyond the entry text": 1, "from the fix round": 1, "unknown": 1})
        self.assertEqual(exam_finding_numbers.numbers([]), {})
        n = run_numbers.numbers("f", [run_numbers.Stage(events[:1], [], [])], find=lambda _sid: None)
        self.assertEqual(run_numbers_table.cells(n)["Examiner findings by cause"], {"task text": "1", "unknown": "1"})


class FlowTest(EntryStage, unittest.TestCase):
    def test_the_brief_asks_for_it_and_the_report_event_holds_it(self):
        self.base()
        batch = self.batch()
        while not any(self.looks(d) for d in batch):
            for d in batch:
                self.answer(d, f"VERDICT: {'PASS' if d['agent'] == 'tester' else 'DONE'}")
            batch = self.batch()
        (session,) = [d for d in batch if self.looks(d)]
        for word in EXAM_CAUSES:
            self.assertIn(f'"{word}" (', session["prompt"])
        self.examine(session, {LOOK: [report("partly met", {**FAULT, "cause": "beyond the entry text"}, word="FIXES")]})
        for d in self.batch():
            if "exam_blocks.py" in d["prompt"]:
                self.take(d)
        log = [json.loads(line) for line in Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8").splitlines()]
        events = {e["task"]: e for e in log if e["ev"] == "report"}
        self.assertEqual(events[LOOK][EXAM_CAUSES_EVENT_KEY], {"E1": "beyond the entry text"})
        self.assertNotIn(EXAM_CAUSES_EVENT_KEY, events["audit-exam-L8"])


if __name__ == "__main__":
    unittest.main()
