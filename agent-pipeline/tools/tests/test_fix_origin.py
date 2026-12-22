"""Step kind reader (field first, step id prefix as fallback) and the fix-plan origin: a dispatch record carries kind and known, and the fix-plan report writes the Origin header."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, steps_fields
from pipeline.configuration import (
    ARCHITECT,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_KIND_KEY,
    EVENT_KNOWN_KEY,
    KIND_AUDIT,
    KIND_FIX_PLAN,
    KIND_MERGE,
    KIND_OTHER,
    MODEL_HAIKU,
    ORCH_LOG,
    WORK_DIR,
)
from pipeline.task_text import has_fix_origin, mark_fix_origin
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "stg"
FIX_TASK = "fix-plan-1"
TASK_2 = "task-2"
TASK_3 = "task-3"
TASK_2_FILE = "task-2.md"
ORIGIN = "Origin: fix-plan"
TASKS_MD = "# Stage: stg\nGoal: g\nflags: \n\n## Tasks\n- task-1 build - review: wave W1\n\n## Graph\nwave 1: task-1\n"


def task_text(tid, extra=""):
    """-> the text of task file TID: a title line, a Goal and an optional extra line."""
    return f"# {tid}: build\nGoal: build\n{extra}Done: the unit tests pass\n"


class KindOfTaskTest(unittest.TestCase):
    def test_prefix_gives_kind(self):
        cases = {
            "fix-plan-2": KIND_FIX_PLAN,
            "audit-sec-2": KIND_AUDIT,
            "audit-arch-opus": KIND_AUDIT,
            "merge-w1-3": KIND_MERGE,
            "dev-1": KIND_OTHER,
        }
        for task_id, want in cases.items():
            with self.subTest(task_id=task_id):
                self.assertEqual(steps_fields.kind_of_task(task_id), want)

    def test_none_or_empty_is_other(self):
        self.assertEqual(steps_fields.kind_of_task(None), KIND_OTHER)
        self.assertEqual(steps_fields.kind_of_task(""), KIND_OTHER)


class StepKindTest(unittest.TestCase):
    def test_field_beats_reworded_step_id(self):
        e = {"ev": EV_DISPATCH, "id": "d1", "task": "reworded-step", "kind": KIND_FIX_PLAN}
        self.assertEqual(steps_fields.step_kind(e), KIND_FIX_PLAN)

    def test_field_absent_gives_prefix_result(self):
        e = {"ev": EV_DISPATCH, "id": "d1", "task": "audit-ux-1"}
        self.assertEqual(steps_fields.step_kind(e), KIND_AUDIT)

    def test_unknown_field_value_falls_back_to_prefix(self):
        e = {"ev": EV_DISPATCH, "id": "d1", "task": "audit-sec-1", "kind": "bogus"}
        self.assertEqual(steps_fields.step_kind(e), KIND_AUDIT)

    def test_non_string_field_and_no_task_fall_back_to_id(self):
        e = {"ev": EV_DISPATCH, "id": "fix-plan-9", "task": None, "kind": 5}
        self.assertEqual(steps_fields.step_kind(e), KIND_FIX_PLAN)

    def test_non_string_task_id_does_not_raise(self):
        e = {"ev": EV_DISPATCH, "id": 7, "task": 42}
        self.assertEqual(steps_fields.step_kind(e), KIND_OTHER)

    def test_report_reads_kind_of_its_dispatch_by_id(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "d1", "task": "reworded-step", "kind": KIND_AUDIT},
            {"ev": EV_REPORT, "id": "d1", "task": "fix-plan-1"},
        ]
        kinds = steps_fields.dispatch_kinds(evs)
        self.assertEqual(steps_fields.step_kind(evs[1], kinds), KIND_AUDIT)

    def test_report_without_dispatch_kind_falls_back_to_prefix(self):
        report = {"ev": EV_REPORT, "id": "d2", "task": "fix-plan-1"}
        self.assertEqual(steps_fields.step_kind(report, {}), KIND_FIX_PLAN)
        self.assertEqual(steps_fields.step_kind(report), KIND_FIX_PLAN)

    def test_reordered_report_before_its_dispatch_reads_the_kind(self):
        report = {"ev": EV_REPORT, "id": "d1", "task": "reworded-step"}
        dispatch = {"ev": EV_DISPATCH, "id": "d1", "task": "reworded-step", "kind": KIND_MERGE}
        kinds = steps_fields.dispatch_kinds([report, dispatch])
        self.assertEqual(steps_fields.step_kind(report, kinds), KIND_MERGE)

    def test_retry_dispatches_carry_the_same_kind(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "d1", "task": "fix-plan-1", "kind": KIND_FIX_PLAN},
            {"ev": EV_DISPATCH, "id": "d2", "task": "fix-plan-1", "kind": KIND_FIX_PLAN},
        ]
        kinds = steps_fields.dispatch_kinds(evs)
        self.assertEqual(kinds, {"d1": KIND_FIX_PLAN, "d2": KIND_FIX_PLAN})

    def test_dispatch_kinds_leaves_out_unlisted_values(self):
        evs = [
            {"ev": EV_DISPATCH, "id": "d1", "task": "dev-1", "kind": "bogus"},
            {"ev": EV_DISPATCH, "id": "d2", "task": "dev-2"},
        ]
        self.assertEqual(steps_fields.dispatch_kinds(evs), {})


class FixOriginTest(unittest.TestCase):
    """Drives _record_dispatch and cmd_report on a real temp stage folder."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.w = os.path.join(self.d, WORK_DIR, STAGE)
        os.makedirs(self.w)
        Path(self.w, "TASKS.md").write_text(TASKS_MD, encoding="utf-8")
        Path(self.w, "task-1.md").write_text(task_text("task-1"), encoding="utf-8")
        self.log = os.path.join(self.w, ORCH_LOG)
        self.args = SimpleNamespace(dir=self.d, stage=STAGE)

    def record(self, i, task=FIX_TASK, role=ARCHITECT):
        """Run _record_dispatch for a new dispatch I of TASK; -> the dispatch dict it was given."""
        d = {"id": i, "task": task, "role": role, "agent": role, "model": MODEL_HAIKU, "prompt": "p"}
        cli_orch._record_dispatch(self.args, self.log, read_jsonl(self.log), d)
        return d

    def report(self, i):
        """Run cmd_report for dispatch I with a DONE report."""
        args = SimpleNamespace(dir=self.d, stage=STAGE, id=i, text="VERDICT: DONE\nfix plan written\n", replace=False, override=False)
        with mock.patch.object(cli_orch, "jprint"):
            cli_orch.cmd_report(args)

    def dispatch_event(self, i):
        return next(e for e in read_jsonl(self.log) if e.get("ev") == "dispatch" and e["id"] == i)

    def origin_ids(self):
        """-> the sorted ids of the task files of the stage folder that carry the Origin header."""
        return sorted(p[:-3] for p in os.listdir(self.w) if p.startswith("task-") and ORIGIN in Path(self.w, p).read_text(encoding="utf-8"))

    def test_dispatch_event_carries_kind_and_known_but_returned_dict_only_kind(self):
        d = self.record("a1")
        event = self.dispatch_event("a1")
        self.assertEqual(event[EVENT_KIND_KEY], KIND_FIX_PLAN)
        self.assertEqual(event[EVENT_KNOWN_KEY], ["task-1"])
        self.assertEqual(d["kind"], KIND_FIX_PLAN)
        self.assertNotIn(EVENT_KNOWN_KEY, d)

    def test_dispatch_of_a_plain_step_has_kind_other_and_no_known(self):
        d = self.record("a2", task="task-1", role="reviewer")
        event = self.dispatch_event("a2")
        self.assertEqual(event[EVENT_KIND_KEY], KIND_OTHER)
        self.assertNotIn(EVENT_KNOWN_KEY, event)
        self.assertEqual(d["kind"], KIND_OTHER)

    def test_killed_round_marks_the_tasks_of_both_rounds(self):
        self.record("a1")
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2), encoding="utf-8")  # round 1 writes, then is killed: no report
        self.record("a2")
        self.assertEqual(self.dispatch_event("a2")[EVENT_KNOWN_KEY], ["task-1"])  # carried forward, not the files now
        Path(self.w, TASK_3 + ".md").write_text(task_text(TASK_3), encoding="utf-8")
        self.report("a2")
        self.assertEqual(self.origin_ids(), [TASK_2, TASK_3])

    def test_retry_after_a_report_starts_a_fresh_known(self):
        self.record("a1")
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2), encoding="utf-8")
        self.report("a1")
        self.record("a2")
        self.assertEqual(self.dispatch_event("a2")[EVENT_KNOWN_KEY], ["task-1", TASK_2])

    def test_replan_keeps_the_origin_header_and_adds_nothing_twice(self):
        self.record("a1")
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2), encoding="utf-8")
        self.report("a1")
        before = Path(self.w, TASK_2_FILE).read_text(encoding="utf-8")
        Path(self.w, "TASKS.md").write_text(TASKS_MD.replace("wave W1", "wave W2").replace("wave 1:", "wave 2:"), encoding="utf-8")
        self.record("a2")
        self.report("a2")
        self.assertEqual(Path(self.w, TASK_2_FILE).read_text(encoding="utf-8"), before)
        self.assertEqual(self.origin_ids(), [TASK_2])

    def test_known_task_file_stays_byte_identical(self):
        self.record("a1")
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2), encoding="utf-8")
        before = Path(self.w, "task-1.md").read_bytes()
        self.report("a1")
        self.assertEqual(Path(self.w, "task-1.md").read_bytes(), before)

    def test_lead_added_task_outside_a_fix_plan_step_gets_no_origin(self):
        self.record("a1")
        self.report("a1")
        Path(self.w, "task-9.md").write_text(task_text("task-9"), encoding="utf-8")
        self.record("a2", task="task-1", role=ARCHITECT)
        self.report("a2")
        self.assertNotIn("task-9", self.origin_ids())

    def test_audit_fix_line_is_untouched_and_origin_is_added(self):
        self.record("a1")
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2, extra="Audit-fix: yes\n"), encoding="utf-8")
        self.report("a1")
        text = Path(self.w, TASK_2_FILE).read_text(encoding="utf-8")
        self.assertEqual(text.count("Audit-fix: yes\n"), 1)
        self.assertIn(ORIGIN, text)

    def test_fenced_origin_quote_is_not_a_header_so_the_file_gets_one(self):
        fenced = "```\nOrigin: fix-plan\n```\n"
        self.record("a1")
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2, extra=fenced), encoding="utf-8")  # written by the round, after its dispatch
        self.report("a1")
        text = Path(self.w, TASK_2_FILE).read_text(encoding="utf-8")
        self.assertTrue(has_fix_origin(text))
        self.assertIn(fenced, text)

    def test_mark_fix_origin_writes_nothing_on_second_call_with_same_known(self):
        Path(self.w, TASK_2_FILE).write_text(task_text(TASK_2), encoding="utf-8")
        self.assertEqual(mark_fix_origin(self.w, ["task-1"]), [TASK_2])
        before = Path(self.w, TASK_2_FILE).read_bytes()
        self.assertEqual(mark_fix_origin(self.w, ["task-1"]), [])
        self.assertEqual(Path(self.w, TASK_2_FILE).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
