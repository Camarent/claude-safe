"""The steps readers that moved from report text to marks (steps_gate.plan_gap, steps_gate._gate_veto, steps._no_fix, steps._gap_text,
steps_review GATES_LINE, DIFF_SHA_RE and nit_only): stored marks decide although the report file lacks the line; an event with no stored
marks gives the old text reading; a replanned report keeps the stored route; a retry's newest report decides; the route of one event does
not depend on the other events' order or on the task's wave."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps, steps_gate, steps_review
from pipeline.configuration import BLOCKED, DONE, ESCALATE, EV_DISPATCH, EV_REPORT, FAIL, PASS
from pipeline.configuration.event_causes import CAUSE_PREREVIEW, EVENT_CAUSE_KEY
from pipeline.configuration.limits import DIFF_SHA_LEN
from pipeline.configuration.status_marks import EVENT_MARKS_KEY
from pipeline.report_marks import text_marks

PLAN_GAP_TEXT = "ESCALATE: PLAN GAP: missing: the brief names no file\n"
NO_FIX_TEXT = "BLOCKED: NO FIX: upstream package has no fixed version\n"
GATE_TEXT = "VERDICT: FAIL\njudge FAIL [plan_error]: brief wrong\n"  # the judge line is the report's second line
PLAIN_TEXT = "the report body, no marker line\n"
NITS = "wrong 0, risky 0, nit 2\n- rename the helper foo\n- drop the unused import bar\n"
REAL = "wrong 1, risky 0, nit 1\n- pipeline/x.py:12 returns the wrong value\n- rename the helper foo\n"
DIFF = "D"  # the diff the pre-review hashed in the tests
DISP_RESULT = {"action": "dispatch", "role": "dev"}


def _event(d, name, text, verdict, role="dev", stored=None):
    """A report event over a file in D holding TEXT; STORED (a text whose reading is kept) is the event's marks field when given."""
    path = os.path.join(d, name)
    Path(path).write_text(text, encoding="utf-8")
    ev = {"ev": EV_REPORT, "id": name, "role": role, "verdict": verdict, "file": path}
    if stored is not None:
        ev[EVENT_MARKS_KEY] = text_marks(stored)
    return ev


class ReportMarksStepsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.a = SimpleNamespace(stage="s", dir=self.d, session=None)

    def _report(self, name, text, verdict, role="dev", stored=None):
        return _event(self.d, name, text, verdict, role, stored)

    def _plan(self, waves):
        """Write TASKS.md and one task file per task of WAVES ({task id: wave number}) into the plan dir."""
        Path(self.d, "TASKS.md").write_text("".join(f"- {tid} W{w}\n" for tid, w in waves.items()), encoding="utf-8")
        for tid, w in waves.items():
            Path(self.d, f"{tid}.md").write_text(f"# {tid}\nWave: W{w}\n", encoding="utf-8")

    def test_stored_plan_gap_decides_when_file_lacks_the_line(self):
        last = self._report("dev-1.md", PLAIN_TEXT, ESCALATE, stored=PLAN_GAP_TEXT)
        self.assertTrue(steps_gate.plan_gap(last))

    def test_event_without_marks_reads_the_text_as_before(self):
        self.assertFalse(steps_gate.plan_gap(self._report("dev-2.md", PLAIN_TEXT, ESCALATE)))
        self.assertTrue(steps_gate.plan_gap(self._report("dev-3.md", PLAN_GAP_TEXT, ESCALATE)))

    def test_replanned_report_keeps_the_stored_route(self):
        self._plan({"task-1": 1})
        last = self._report("dev-4.md", PLAN_GAP_TEXT, ESCALATE, stored=PLAN_GAP_TEXT)
        before = steps_gate.plan_gap(last)
        self._plan({"task-1": 9})  # TASKS.md and the task file rewritten after the report event: the task moved to another wave
        Path(last["file"]).write_text("replanned: the report was rewritten after the event\n", encoding="utf-8")
        self.assertEqual(steps_gate.plan_gap(last), before)
        self.assertTrue(before)

    def test_retry_newest_report_decides(self):
        old = self._report("dev-5.md", PLAN_GAP_TEXT, ESCALATE, stored=PLAN_GAP_TEXT)
        new = self._report("dev-6.md", PLAIN_TEXT, ESCALATE, stored=PLAIN_TEXT)
        task = {"id": "task-1"}
        # the step's own selection (the last report of the task in the event list) picks the newest report
        self.assertIsNone(steps_gate.straight_to_sonnet(self.a, task, [old, new]))
        self.assertIs(steps_gate.straight_to_sonnet(self.a, task, [new, old]), old)

    def test_reordered_events_give_the_same_route_per_event(self):
        self._plan({"t1": 1, "t2": 1, "t3": 2})
        events = {
            "t1-dev.md": self._report("t1-dev.md", PLAN_GAP_TEXT, ESCALATE, stored=PLAN_GAP_TEXT),
            "t2-dev.md": self._report("t2-dev.md", PLAIN_TEXT, ESCALATE, stored=PLAIN_TEXT),
            "t3-dev.md": self._report("t3-dev.md", PLAN_GAP_TEXT, ESCALATE, stored=PLAN_GAP_TEXT),
        }
        expected = {"t1-dev.md": True, "t2-dev.md": False, "t3-dev.md": True}
        names = ["t1-dev.md", "t2-dev.md", "t3-dev.md"]
        orders = [names, names[::-1], ["t2-dev.md", "t3-dev.md", "t1-dev.md"]]
        for order in orders:
            routes = {n: bool(steps_gate.plan_gap(events[n])) for n in order}
            self.assertEqual(routes, expected)
        self._plan({"t1": 2, "t2": 3, "t3": 1})  # tasks moved to other waves between the events
        for order in orders:
            self.assertEqual({n: bool(steps_gate.plan_gap(events[n])) for n in order}, expected)

    def test_stored_no_fix_decides_when_file_lacks_the_line(self):
        last = self._report("dev-7.md", PLAIN_TEXT, BLOCKED, stored=NO_FIX_TEXT)
        self.assertEqual(steps._no_fix(last), "upstream package has no fixed version")

    def test_event_without_marks_no_fix_reads_the_text(self):
        self.assertIsNone(steps._no_fix(self._report("dev-8.md", PLAIN_TEXT, BLOCKED)))
        self.assertEqual(steps._no_fix(self._report("dev-9.md", NO_FIX_TEXT, BLOCKED)), "upstream package has no fixed version")

    def test_no_fix_stored_on_a_done_report_is_not_a_route(self):
        self.assertIsNone(steps._no_fix(self._report("dev-10.md", NO_FIX_TEXT, DONE, stored=NO_FIX_TEXT)))

    def test_gap_text_prefers_stored_plan_gap_text(self):
        last = self._report("dev-11.md", PLAIN_TEXT, ESCALATE, stored=PLAN_GAP_TEXT)
        self.assertEqual(steps._gap_text(last), "missing: the brief names no file")

    def test_gap_text_without_marks_reads_the_text(self):
        self.assertEqual(steps._gap_text(self._report("dev-12.md", PLAN_GAP_TEXT, ESCALATE)), "missing: the brief names no file")

    def test_stored_gate_veto_decides_when_file_lacks_the_line(self):
        rep = self._report("gate-1.md", PLAIN_TEXT, FAIL, role="gate", stored=GATE_TEXT)
        fail = {"file": os.path.join(self.d, "fail.md")}
        msg = steps_gate._gate_veto(self.a, {"id": "task-1"}, fail, rep)["message"]
        self.assertIn("plan error: brief wrong; the brief must change", msg)

    def test_event_without_marks_gate_veto_reads_the_text(self):
        fail = {"file": os.path.join(self.d, "fail.md")}
        plain = self._report("gate-2.md", PLAIN_TEXT, FAIL, role="gate")
        self.assertIn("(no reason)", steps_gate._gate_veto(self.a, {"id": "task-1"}, fail, plain)["message"])
        judged = self._report("gate-3.md", GATE_TEXT, FAIL, role="gate")
        self.assertIn("plan error: brief wrong; the brief must change", steps_gate._gate_veto(self.a, {"id": "task-1"}, fail, judged)["message"])


class ReviewReadersTest(unittest.TestCase):
    """The steps_review readers: the Gates: line (_gates_rework), the pre-review diff-sha (_prereview_done) and the nit-only test (_after_reviewer)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.a = SimpleNamespace(stage="s", dir=self.d, session=None)
        self.task = {"id": "task-1"}
        disp = mock.patch.object(steps_review, "dispatch_task", return_value=DISP_RESULT)
        self.disp = disp.start()
        self.addCleanup(disp.stop)

    def test_stored_gates_line_decides_when_file_lacks_the_line(self):
        done = _event(self.d, "dev-g1.md", "Done.\n", DONE, stored="Gates: lint RAN ok\n")
        with (
            mock.patch.object(steps_review, "task_gates_on", return_value=False),
            mock.patch.object(steps_review, "project", return_value={}),
            mock.patch.object(steps_review, "gates_of", return_value=["lint"]),
        ):
            self.assertIsNone(steps_review._gates_rework(self.a, self.task, [done], "r1"))
        self.disp.assert_not_called()

    def test_event_without_marks_gates_line_reads_the_text(self):
        plain = _event(self.d, "dev-g2.md", "Done.\n", DONE)
        with (
            mock.patch.object(steps_review, "task_gates_on", return_value=False),
            mock.patch.object(steps_review, "project", return_value={}),
            mock.patch.object(steps_review, "gates_of", return_value=["lint"]),
        ):
            self.assertEqual(steps_review._gates_rework(self.a, self.task, [plain], "r1"), DISP_RESULT)
        self.disp.assert_called_once()

    def _pre_fail(self, name, stored=None):
        """A pre-review dispatch and its FAIL report (the file has no diff-sha line)."""
        dispatch = {"ev": EV_DISPATCH, "task": "task-1", "id": name, "role": "script", EVENT_CAUSE_KEY: CAUSE_PREREVIEW}
        report = _event(self.d, name, "VERDICT: FAIL\n", FAIL, role="script", stored=stored)
        report["task"] = "task-1"
        return [dispatch, report]

    def test_stored_diff_sha_decides_when_file_lacks_the_line(self):
        sha = hashlib.sha256(DIFF.encode("utf-8")).hexdigest()[:DIFF_SHA_LEN]
        evs = self._pre_fail("pre-1.md", stored=f"diff-sha: {sha}\n")
        with mock.patch.object(steps_review, "_pre_review_diff", return_value=DIFF):
            self.assertTrue(steps_review._prereview_done(self.a, self.task, evs))

    def test_event_without_marks_diff_sha_reads_the_text(self):
        sha = hashlib.sha256(DIFF.encode("utf-8")).hexdigest()[:DIFF_SHA_LEN]
        with mock.patch.object(steps_review, "_pre_review_diff", return_value=DIFF), mock.patch.object(steps_review, "_files_unchanged", return_value=False):
            self.assertFalse(steps_review._prereview_done(self.a, self.task, self._pre_fail("pre-2.md")))
            evs = self._pre_fail("pre-3.md")
            Path(evs[1]["file"]).write_text(f"VERDICT: FAIL\ndiff-sha: {sha}\n", encoding="utf-8")
            self.assertTrue(steps_review._prereview_done(self.a, self.task, evs))

    def test_stored_nit_only_decides_when_file_lacks_the_nit_text(self):
        last = _event(self.d, "rev-n1.md", REAL, FAIL, role="reviewer", stored=NITS)
        log = mock.Mock()
        out = steps_review.after_reviewer(
            self.a, self.task, [last], "r9", SimpleNamespace(rounds=steps_review.NIT_TIER_ROUNDS), last, steps_review.ReviewerDeps(self.disp, 0, log)
        )
        self.assertIsNone(out)
        self.assertEqual(log.call_args.args[1]["verdict"], PASS)
        self.disp.assert_not_called()

    def test_event_without_marks_nit_only_reads_the_text(self):
        last = _event(self.d, "rev-n2.md", NITS, FAIL, role="reviewer")
        log = mock.Mock()
        out = steps_review.after_reviewer(
            self.a, self.task, [last], "r9", SimpleNamespace(rounds=steps_review.NIT_TIER_ROUNDS), last, steps_review.ReviewerDeps(self.disp, 0, log)
        )
        self.assertIsNone(out)
        self.assertEqual(log.call_args.args[1]["verdict"], PASS)


if __name__ == "__main__":
    unittest.main()
