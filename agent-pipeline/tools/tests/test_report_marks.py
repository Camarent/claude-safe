"""Report marks: the status block parser, the stricter-verdict rule, record_marks and the marks reader (old events keep the text reading)."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import report_marks, verdicts
from pipeline.configuration import BLOCKED, DEV, DONE, ESCALATE, FAIL, MERGER, PASS, REVIEWER
from pipeline.configuration.status_marks import (
    EVENT_MARKS_KEY,
    MARK_COUNTS,
    MARK_NEED,
    MARK_PLAN_ERROR,
    MARK_PLAN_GAP,
    MARK_SOURCE,
    MARK_VERDICT,
    SOURCE_BLOCK,
    SOURCE_TEXT,
)
from pipeline.configuration.step_texts import UNCLEAR_REASONS


def _block(**fields) -> str:
    """A report tail holding one status block with FIELDS."""
    return "\n```json status\n" + json.dumps(fields) + "\n```\n"


def _report(tmp: Path, name: str, text: str) -> Path:
    path = tmp / name
    path.write_text(text, encoding="utf-8")
    return path


class StatusBlockTest(unittest.TestCase):
    def test_valid_block_keeps_verdict_and_counts(self):
        block = verdicts.status_block("VERDICT: FAIL\n" + _block(verdict="FAIL", counts={"wrong": 1, "risky": 0, "nit": 0}))
        self.assertEqual(block, {MARK_VERDICT: "FAIL", MARK_COUNTS: {"wrong": 1, "risky": 0, "nit": 0}})

    def test_no_fence_is_none(self):
        self.assertIsNone(verdicts.status_block("VERDICT: PASS\nall good"))

    def test_two_fences_are_none(self):
        text = _block(verdict="PASS") + _block(verdict="FAIL")
        self.assertIsNone(verdicts.status_block(text))

    def test_bad_json_is_none(self):
        self.assertIsNone(verdicts.status_block("\n```json status\n{verdict: FAIL\n```\n"))

    def test_not_an_object_is_none(self):
        self.assertIsNone(verdicts.status_block('\n```json status\n["FAIL"]\n```\n'))

    def test_unknown_verdict_is_none(self):
        self.assertIsNone(verdicts.status_block(_block(verdict="MAYBE")))

    def test_missing_verdict_is_none(self):
        self.assertIsNone(verdicts.status_block(_block(counts={"wrong": 0, "risky": 0, "nit": 0})))

    def test_wrong_typed_field_drops_alone(self):
        block = verdicts.status_block(_block(verdict="FAIL", counts="two", need="missing brief"))
        self.assertEqual(block, {MARK_VERDICT: "FAIL", MARK_NEED: "missing brief"})

    def test_wrong_shape_plan_gap_and_gate_drop_alone(self):
        block = verdicts.status_block(_block(verdict="FAIL", plan_gap="oops", gate={}, need="x"))
        self.assertEqual(block, {MARK_VERDICT: "FAIL", MARK_NEED: "x"})
        block = verdicts.status_block(_block(verdict="FAIL", plan_gap={"cause": 1, "text": "t"}))
        self.assertEqual(block, {MARK_VERDICT: "FAIL"})


class StricterVerdictTest(unittest.TestCase):
    def test_block_fail_raises_line_pass(self):
        text = "VERDICT: PASS\n" + _block(verdict="FAIL")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)

    def test_agreeing_success_block_keeps_line_verdict(self):
        for role, word in ((REVIEWER, PASS), (DEV, DONE)):
            with self.subTest(role=role):
                text = f"VERDICT: {word}\n" + _block(verdict=word)
                self.assertEqual(verdicts.verdict(role, text), (word, "report line"))

    def test_block_pass_never_loosens_line_fail(self):
        text = "VERDICT: FAIL\n- wrong: x\n" + _block(verdict="PASS")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)

    def test_block_escalate_over_line_fail(self):
        text = "VERDICT: FAIL\n- wrong: x\n" + _block(verdict="ESCALATE")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], ESCALATE)

    def test_block_fail_never_lowers_line_escalate(self):
        text = "VERDICT: ESCALATE\nESCALATE: security class in the diff\n" + _block(verdict="FAIL")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], ESCALATE)

    def test_block_word_not_allowed_for_role_is_safe_verdict(self):
        text = "VERDICT: DONE\n" + _block(verdict=FAIL)
        verdict, reason = verdicts.verdict(DEV, text)
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(DONE, reason)

    def test_block_defect_turns_zero_count_downgrade_off(self):
        text = "VERDICT: ESCALATE\nwrong 0, risky 0, nit 0\n"
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], PASS)
        self.assertEqual(
            verdicts.verdict(REVIEWER, text + _block(verdict="ESCALATE", counts={"wrong": 1, "risky": 0, "nit": 0})),
            (FAIL, verdicts.STUB_REASON),
        )

    def test_escalate_line_and_escalate_block_zero_counts_take_the_downgrade(self):
        text = "VERDICT: ESCALATE\nwrong 0, risky 0, nit 0\n" + _block(verdict="ESCALATE")
        verdict, reason = verdicts.verdict(REVIEWER, text)
        self.assertEqual(verdict, PASS)
        self.assertTrue(reason.startswith("escalate_downgraded:"), reason)

    def test_unlabelled_dev_done_and_done_block_stay_done(self):
        text = "All tests passed.\n" + _block(verdict=DONE)
        self.assertEqual(verdicts.verdict(DEV, text)[0], DONE)

    def test_unlabelled_reviewer_pass_and_pass_block_stay_pass(self):
        plain = verdicts.verdict(REVIEWER, "All checked.\nPASS\n")
        self.assertEqual(plain[0], PASS)
        # the block goes before the bare word: after it, the fence is the last line and no final word is read
        self.assertEqual(verdicts.verdict(REVIEWER, "All checked.\n" + _block(verdict=PASS) + "PASS\n"), plain)

    def test_fail_stub_and_fail_block_change_nothing(self):
        plain = verdicts.verdict(REVIEWER, "VERDICT: FAIL\n")
        self.assertEqual(verdicts.verdict(REVIEWER, "VERDICT: FAIL\n" + _block(verdict="FAIL")), plain)

    def test_merger_block_need_is_blocked(self):
        text = "VERDICT: DONE\n" + _block(verdict="DONE", need="denied commit")
        self.assertEqual(verdicts.verdict(MERGER, text)[0], BLOCKED)

    def test_no_block_keeps_old_result(self):
        text = "VERDICT: PASS\nall good"
        self.assertEqual(verdicts.verdict(REVIEWER, text), (PASS, "report line"))

    def test_block_less_strict_keeps_original_unclear_reason(self):
        text = "no verdict line in this dev report\n" + _block(verdict=ESCALATE)
        word, reason = verdicts.verdict(DEV, text)
        self.assertEqual(word, BLOCKED)
        self.assertIn(reason, UNCLEAR_REASONS)


class RecordAndReadMarksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="marks-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_text_marks_read_plan_error_with_default_detail(self):
        marks = report_marks.text_marks("VERDICT: FAIL\nPLAN-ERROR:\n")
        self.assertEqual(marks[MARK_PLAN_ERROR], "no detail given")

    def test_gate_second_line_without_judge_form_is_the_why(self):
        marks = report_marks.text_marks("VERDICT: FAIL\njudge says no\nmore\n")
        self.assertEqual(marks["gate"], {"kind": "", "why": "judge says no"})

    def test_record_marks_without_block_is_text_source(self):
        marks = report_marks.record_marks("VERDICT: FAIL\nPLAN-ERROR: fix task 2\n", FAIL)
        self.assertEqual(marks[MARK_SOURCE], SOURCE_TEXT)
        self.assertEqual(marks[MARK_PLAN_ERROR], "fix task 2")

    def test_block_string_wins_and_flag_ors(self):
        text = "VERDICT: FAIL\nPLAN-ERROR: from text\nEXACT-FIX: a.py:3 x = 1\n" + _block(verdict="FAIL", plan_error="from block")
        marks = report_marks.record_marks(text, FAIL)
        self.assertEqual(marks[MARK_PLAN_ERROR], "from block")
        self.assertTrue(marks["exact_fix"])
        self.assertEqual(marks[MARK_SOURCE], SOURCE_BLOCK)

    def test_empty_block_value_keeps_text_mark(self):
        text = "VERDICT: FAIL\nPLAN-ERROR: fix task 2\n" + _block(verdict="FAIL", plan_error="", no_fix="")
        marks = report_marks.record_marks(text, FAIL)
        self.assertEqual(marks[MARK_PLAN_ERROR], "fix task 2")
        self.assertEqual(marks["no_fix"], "")

    def test_block_alone_never_sets_nit_only(self):
        marks = report_marks.record_marks("VERDICT: PASS\n" + _block(verdict="PASS", nit_only=True), PASS)
        self.assertFalse(marks["nit_only"])

    def test_old_event_equals_text_reading(self):
        path = _report(self.tmp, "r1.md", "VERDICT: FAIL\nPLAN-ERROR: fix it\n")
        self.assertEqual(report_marks.marks({"file": str(path)}), report_marks.text_marks(path.read_text(encoding="utf-8")))

    def test_bad_stored_field_falls_back_to_text(self):
        path = _report(self.tmp, "r2.md", "VERDICT: FAIL\nPLAN-ERROR: from text\n")
        event = {"file": str(path), EVENT_MARKS_KEY: {MARK_PLAN_ERROR: 7, "exact_fix": True}}
        marks = report_marks.marks(event)
        self.assertEqual(marks[MARK_PLAN_ERROR], "from text")
        self.assertTrue(marks["exact_fix"])

    def test_stored_wrong_shape_plan_gap_and_gate_fall_back_to_text(self):
        path = _report(self.tmp, "r3.md", "VERDICT: FAIL\nESCALATE: PLAN GAP - missing: x\njudge FAIL [kind]: why\n")
        event = {"file": str(path), EVENT_MARKS_KEY: {MARK_PLAN_GAP: "oops", "gate": {}}}
        marks = report_marks.marks(event)
        text_read = report_marks.text_marks(path.read_text(encoding="utf-8"))
        self.assertEqual(marks[MARK_PLAN_GAP], text_read[MARK_PLAN_GAP])
        self.assertEqual(marks["gate"], text_read["gate"])

    def test_undecodable_report_file_is_read_not_raised(self):
        path = self.tmp / "bytes.md"
        path.write_bytes(b"VERDICT: FAIL\n\xff\nPLAN-ERROR: after bad byte\n")
        self.assertEqual(report_marks.marks({"file": str(path)})[MARK_PLAN_ERROR], "after bad byte")

    def test_unreadable_report_path_reads_as_empty(self):
        self.assertEqual(report_marks.marks({"file": str(self.tmp)}), report_marks.text_marks(""))

    def test_replan_rewrites_leave_stored_marks_identical(self):
        path = _report(self.tmp, "r3.md", "VERDICT: FAIL\nPLAN-ERROR: task 4 wrong\n")
        event = {"file": str(path), EVENT_MARKS_KEY: report_marks.record_marks(path.read_text(encoding="utf-8"), FAIL)}
        before = report_marks.marks(event)
        _report(self.tmp, "tasks.md", "task list rewritten\n")
        self.assertEqual(report_marks.marks(event), before)

    def test_retry_newer_report_decides(self):
        older = _report(self.tmp, "old.md", "VERDICT: FAIL\nPLAN-ERROR: first try\n")
        newer = _report(self.tmp, "new.md", "VERDICT: DONE\n")
        self.assertEqual(report_marks.marks({"file": str(older)})[MARK_PLAN_ERROR], "first try")
        self.assertEqual(report_marks.marks({"file": str(newer)})[MARK_PLAN_ERROR], "")

    def test_reordered_wave_events_read_their_own_marks(self):
        first = _report(self.tmp, "t1.md", "VERDICT: FAIL\nPLAN-ERROR: task one\n")
        second = _report(self.tmp, "t2.md", "VERDICT: FAIL\nPLAN-ERROR: task two\n")
        events = [{"file": str(second)}, {"file": str(first)}, {"file": str(second)}]
        self.assertEqual([report_marks.marks(e)[MARK_PLAN_ERROR] for e in events], ["task two", "task one", "task two"])


if __name__ == "__main__":
    unittest.main()
