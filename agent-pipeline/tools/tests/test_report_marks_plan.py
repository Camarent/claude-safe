"""Report marks readers of the plan, phase context and retro: a status block makes a verdict, gap count or RETRO list stricter; no block or a bad block keeps the old reading.
Replan, retry and reordered-wave reads give the same result: the readers take the report text, not the order of the files around it."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phase_context, plan_review, plan_run, report_marks  # import after the sys.path insert above
from retro import retro_numbers

BAD_BLOCK = "```json status\n{not json\n```"  # a status block whose JSON does not parse


def block(fields) -> str:
    """The status block text of FIELDS, built by the production helper."""
    return report_marks.status_fence(fields)


class ReportMarksPlanTest(unittest.TestCase):
    def _file(self, text, name="report.md") -> str:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    # verdict_of (plan_run): the status block raises the verdict, never lowers it
    def test_verdict_of_conflict_takes_stricter_block(self):
        text = f"done\nVERDICT: DONE\n{block({'verdict': 'BLOCKED'})}"
        self.assertEqual(plan_run.verdict_of(text), "BLOCKED")

    def test_verdict_of_block_never_loosens(self):
        text = f"VERDICT: BLOCKED\n{block({'verdict': 'DONE'})}"
        self.assertEqual(plan_run.verdict_of(text), "BLOCKED")

    def test_verdict_of_no_block_keeps_text_verdict(self):
        self.assertEqual(plan_run.verdict_of("done\nVERDICT: DONE"), "DONE")

    def test_verdict_of_bad_block_keeps_text_verdict(self):
        self.assertEqual(plan_run.verdict_of(f"VERDICT: DONE\n{BAD_BLOCK}"), "DONE")

    def test_verdict_of_no_verdict_line_takes_block(self):
        self.assertEqual(plan_run.verdict_of(f"no verdict line\n{block({'verdict': 'BLOCKED'})}"), "BLOCKED")

    def test_verdict_of_no_verdict_line_bad_block_stays_empty(self):
        self.assertEqual(plan_run.verdict_of(f"no verdict line\n{BAD_BLOCK}"), "")

    # parse_verdict (plan_review): same rule with DONE, FAIL and BLOCKED
    def test_parse_verdict_conflict_never_done(self):
        text = f"VERDICT: DONE\n{block({'verdict': 'FAIL'})}"
        self.assertEqual(plan_review.parse_verdict(text), "FAIL")

    def test_parse_verdict_block_never_loosens(self):
        text = f"VERDICT: FAIL\n{block({'verdict': 'DONE'})}"
        self.assertEqual(plan_review.parse_verdict(text), "FAIL")

    def test_parse_verdict_no_block_keeps_text_verdict(self):
        self.assertEqual(plan_review.parse_verdict("VERDICT: DONE"), "DONE")

    def test_parse_verdict_bad_block_keeps_text_verdict(self):
        self.assertEqual(plan_review.parse_verdict(f"VERDICT: DONE\n{BAD_BLOCK}"), "DONE")

    def test_parse_verdict_no_verdict_line_takes_block(self):
        self.assertEqual(plan_review.parse_verdict(f"no verdict line\n{block({'verdict': 'FAIL'})}"), "FAIL")

    def test_parse_verdict_no_verdict_line_bad_block_stays_empty(self):
        self.assertEqual(plan_review.parse_verdict(f"no verdict line\n{BAD_BLOCK}"), "")

    def test_parse_verdict_no_verdict_line_block_done_stays_empty(self):
        self.assertEqual(plan_review.parse_verdict(f"no verdict line\n{block({'verdict': 'DONE'})}"), "")

    # parse_gap_tasks (plan_review): the larger count, never a smaller one
    def test_parse_gap_tasks_block_larger_wins(self):
        self.assertEqual(plan_review.parse_gap_tasks(f"GAP-TASKS: 2\n{block({'verdict': 'FAIL', 'gap_tasks': 5})}"), 5)

    def test_parse_gap_tasks_block_smaller_keeps_line(self):
        self.assertEqual(plan_review.parse_gap_tasks(f"GAP-TASKS: 4\n{block({'verdict': 'FAIL', 'gap_tasks': 1})}"), 4)

    def test_parse_gap_tasks_no_block_counts_gap_lines(self):
        self.assertEqual(plan_review.parse_gap_tasks("GAP: a\nGAP: b"), 2)

    def test_parse_gap_tasks_bad_block_keeps_count(self):
        self.assertEqual(plan_review.parse_gap_tasks(f"GAP: a\nGAP: b\n{BAD_BLOCK}"), 2)

    def test_parse_gap_tasks_bool_block_value_ignored(self):
        self.assertEqual(plan_review.parse_gap_tasks(f"GAP-TASKS: 3\n{block({'verdict': 'FAIL', 'gap_tasks': True})}"), 3)

    # _verdict (phase_context): first line and block of a report file
    def test_phase_context_conflict_takes_stricter_block(self):
        path = self._file(f"VERDICT: DONE\nbody\n{block({'verdict': 'FAIL'})}")
        self.assertEqual(phase_context._verdict(path), "FAIL")

    def test_phase_context_no_block_keeps_first_line(self):
        self.assertEqual(phase_context._verdict(self._file("VERDICT: DONE\nbody")), "DONE")

    def test_phase_context_no_verdict_line_block_done_stays_empty(self):
        self.assertEqual(phase_context._verdict(self._file(f"no verdict line\n{block({'verdict': 'DONE'})}")), "")

    def test_phase_context_bad_block_keeps_first_line(self):
        self.assertEqual(phase_context._verdict(self._file(f"VERDICT: FIXES\nbody\n{BAD_BLOCK}")), "FIXES")

    def test_phase_context_replan_rewrite_of_sibling_files_same_result(self):
        path = self._file(f"VERDICT: DONE\n{block({'verdict': 'FAIL'})}")
        first = phase_context._verdict(path)
        with open(os.path.join(os.path.dirname(path), "TASKS.md"), "w", encoding="utf-8") as fh:
            fh.write("rewritten plan\n")
        self.assertEqual((first, phase_context._verdict(path)), ("FAIL", "FAIL"))

    # retro_lines (report_marks): the block's retro list when valid, else the RETRO lines
    def test_retro_lines_valid_block_wins(self):
        text = f"{block({'verdict': 'DONE', 'retro': [['turns', 'x 3']]})}\nRETRO ctx: other"
        self.assertEqual(report_marks.retro_lines(text), [("turns", "x 3")])

    def test_retro_lines_no_block_reads_retro_lines(self):
        self.assertEqual(report_marks.retro_lines("RETRO ctx: 2 sessions\nRETRO turns: 5 "), [("ctx", "2 sessions"), ("turns", "5")])

    def test_retro_lines_bad_block_reads_retro_lines(self):
        self.assertEqual(report_marks.retro_lines(f"{BAD_BLOCK}\nRETRO ctx: a"), [("ctx", "a")])

    def test_retro_lines_wrong_shape_reads_retro_lines(self):
        text = f"{block({'verdict': 'DONE', 'retro': [['only one']]})}\nRETRO ctx: a"
        self.assertEqual(report_marks.retro_lines(text), [("ctx", "a")])

    def test_retro_block_empty_when_nothing_tripped(self):
        self.assertEqual(report_marks.retro_block([]), [])

    # render (retro_numbers): the RETRO lines stay and the status block carries the same signals
    def test_render_tripped_signal_keeps_retro_line_and_appends_block(self):
        out = retro_numbers.render([("ctx", "a")], [], 0.0)
        self.assertIn("RETRO ctx: a", out.splitlines())
        self.assertIn(block({"verdict": "DONE", "retro": [["ctx", "a"]]}), out)

    def test_render_no_signal_has_no_block(self):
        out = retro_numbers.render([], [], 0.0)
        self.assertIn("RETRO-NUMBERS: nothing tripped", out)
        self.assertNotIn("```", out)

    # replan and retry: the reader is called again after the file was rewritten; the newer text decides. Reordered wave: each report is
    # read on its own, so the order of the reports changes nothing.
    def test_retry_newer_reply_decides(self):
        path = self._file(f"VERDICT: BLOCKED\n{block({'verdict': 'BLOCKED'})}")
        first = phase_context._verdict(path)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("VERDICT: DONE")
        self.assertEqual((first, phase_context._verdict(path)), ("BLOCKED", "DONE"))

    def test_reordered_wave_reports_same_result_each(self):
        reports = {
            "task-1": f"VERDICT: DONE\n{block({'verdict': 'FAIL'})}",
            "task-2": "VERDICT: DONE",
            "task-3": f"VERDICT: FAIL\n{BAD_BLOCK}",
        }
        in_order = {name: plan_review.parse_verdict(text) for name, text in reports.items()}
        moved = {name: plan_review.parse_verdict(reports[name]) for name in reversed(list(reports))}
        self.assertEqual(in_order, moved)
        self.assertEqual(in_order, {"task-1": "FAIL", "task-2": "DONE", "task-3": "FAIL"})


if __name__ == "__main__":
    unittest.main()
