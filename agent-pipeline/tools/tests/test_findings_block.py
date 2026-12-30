"""The status block's findings list: its severities, the counts derived from it, the PASS rules of a reviewer and the malformed cases."""

import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import report_marks, steps_review, verdicts
from pipeline.configuration import EV_REPORT
from pipeline.configuration.status_marks import FINDINGS_BLOCK_REASON, FINDINGS_OVER_FAIL_REASON, MARK_COUNTS, MARK_FINDINGS_ERROR, SEVERITIES, STATUS_BLOCK_ASK
from pipeline.configuration.verdicts import FAIL, PASS, REVIEWER
from pipeline.findings import findings_counts, findings_error
from tests.support.tmpdirs import tracked_mkdtemp

NIT_LINE = "- nit: pipeline/x.py:3 a name could be clearer"


def _item(severity, **extra):
    return {"severity": severity, "file": "pipeline/x.py", "line": 3, "text": "a finding", **extra}


def _report(line, block, body=NIT_LINE):
    """A reviewer report: VERDICT line, one finding line, the status block object BLOCK (dict, or the raw text of the fence body)."""
    payload = block if isinstance(block, str) else json.dumps(block)
    return f"VERDICT: {line}\nwrong 0, risky 0, nit 1\n{body}\n```json status\n{payload}\n```\nREPORT a1"


def _block(verdict, **fields):
    return {"verdict": verdict, **fields}


class FindingSeverities(unittest.TestCase):
    def test_each_severity_is_well_formed(self):
        for severity in SEVERITIES:
            with self.subTest(severity=severity):
                self.assertEqual(findings_error([_item(severity)]), "")

    def test_wrong_and_risky_count(self):
        counts = findings_counts([_item("wrong"), _item("risky"), _item("risky")])
        self.assertEqual(counts, {"wrong": 1, "risky": 2, "nit": 0})

    def test_nit_counts_as_nit(self):
        self.assertEqual(findings_counts([_item("nit")]), {"wrong": 0, "risky": 0, "nit": 1})

    def test_inherited_counts_in_none(self):
        self.assertEqual(findings_counts([_item("inherited")]), {"wrong": 0, "risky": 0, "nit": 0})

    def test_security_area_is_well_formed(self):
        self.assertEqual(findings_error([_item("risky", area="security")]), "")

    def test_empty_list_is_well_formed(self):
        self.assertEqual(findings_error([]), "")

    def test_counts_of_block_derive_from_list(self):
        text = _report("PASS", _block("PASS", counts={"wrong": 0, "risky": 0, "nit": 0}, findings=[_item("wrong")]))
        self.assertEqual(report_marks.record_marks(text, PASS)[MARK_COUNTS], {"wrong": 1, "risky": 0, "nit": 0})


class ReviewerPassRules(unittest.TestCase):
    def test_inherited_and_nit_give_pass_over_fail_line(self):
        text = _report("FAIL", _block("FAIL", findings=[_item("inherited"), _item("nit")]))
        self.assertEqual(verdicts.verdict(REVIEWER, text), (PASS, FINDINGS_OVER_FAIL_REASON))

    def test_plan_error_line_keeps_fail(self):
        text = _report("FAIL", _block("FAIL", findings=[_item("nit")]), body=NIT_LINE + "\nPLAN-ERROR: the task file names a missing symbol")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)

    def test_spec_conflict_line_keeps_fail(self):
        text = _report("FAIL", _block("FAIL", findings=[_item("nit")]), body=NIT_LINE + "\nSPEC-CONFLICT: the Done line contradicts the plan")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)

    def test_check_error_line_keeps_fail(self):
        text = _report("FAIL", _block("FAIL", findings=[_item("nit")]), body=NIT_LINE + "\nCHECK-ERROR: the test harness did not run")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)

    def test_escalate_line_keeps_fail(self):
        text = _report("FAIL", _block("FAIL", findings=[_item("nit")]), body=NIT_LINE + "\nESCALATE: the change opens an auth bypass")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)

    def test_wrong_finding_never_passes(self):
        for severity in ("wrong", "risky"):
            with self.subTest(severity=severity):
                text = _report("PASS", _block("PASS", findings=[_item(severity)]))
                self.assertEqual(verdicts.verdict(REVIEWER, text), (FAIL, FINDINGS_BLOCK_REASON))

    def test_wrong_finding_never_passes_over_fail_line(self):
        text = _report("FAIL", _block("FAIL", findings=[_item("wrong")]))
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)


class MalformedFindings(unittest.TestCase):
    CASES = {
        "not a list": "x",
        "item not an object": ["wrong"],
        "field missing": [{"severity": "nit", "file": "a.py", "text": "t"}],
        "line is a bool": [{"severity": "nit", "file": "a.py", "line": True, "text": "t"}],
        "unknown severity": [_item("major")],
        "area not security": [_item("nit", area="perf")],
    }

    def test_malformed_list_never_passes_and_is_stored(self):
        for name, value in self.CASES.items():
            with self.subTest(case=name):
                text = _report("PASS", _block("PASS", findings=value))
                self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)
                self.assertNotEqual(report_marks.record_marks(text, FAIL)[MARK_FINDINGS_ERROR], "")

    def test_counts_with_risky_and_no_list_never_pass(self):
        text = _report("PASS", _block("PASS", counts={"wrong": 0, "risky": 1, "nit": 0}))
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)
        self.assertNotEqual(report_marks.record_marks(text, FAIL)[MARK_FINDINGS_ERROR], "")

    def test_counts_with_nit_and_no_list_never_pass(self):
        text = _report("PASS", _block("PASS", counts={"wrong": 0, "risky": 0, "nit": 2}))
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)
        self.assertNotEqual(report_marks.record_marks(text, FAIL)[MARK_FINDINGS_ERROR], "")


class MalformedFindingsReview(unittest.TestCase):
    """A reviewer report with a malformed findings list: one free reviewer re-run, then the lead; never a PASS of the task."""

    MALFORMED = _report("PASS", _block("PASS", findings="x"))

    def setUp(self):
        self.dir = tracked_mkdtemp()
        self.a = types.SimpleNamespace(dir=self.dir, stage="s")
        self.task = {"id": "t1"}
        self.disp = mock.Mock(return_value={"action": "dispatch", "role": "reviewer"})
        self.log = mock.Mock()

    def _event(self, rid, text):
        path = os.path.join(self.dir, f"report-{rid}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        verdict = verdicts.verdict(REVIEWER, text)[0]
        return {"ev": EV_REPORT, "id": rid, "task": "t1", "role": REVIEWER, "verdict": verdict, "file": path, "marks": report_marks.record_marks(text, verdict)}

    def _after(self, mine):
        last = mine[-1]
        return steps_review.after_reviewer(
            self.a, self.task, mine, "r9", types.SimpleNamespace(rounds=1), last, steps_review.ReviewerDeps(self.disp, 0, self.log)
        )

    def test_first_malformed_report_reruns_reviewer_free(self):
        first = self._event("r1", self.MALFORMED)
        self.assertEqual(first["verdict"], FAIL)
        out = self._after([first])
        self.assertIs(out, self.disp.return_value)
        self.disp.assert_called_once_with(self.a, self.task, "r9", REVIEWER, free=True, mine=[first])

    def test_second_malformed_report_asks_main(self):
        first = self._event("r1", self.MALFORMED)
        second = self._event("r2", self.MALFORMED)
        out = self._after([first, second])
        self.assertEqual(out["action"], "ask_main")
        self.disp.assert_not_called()

    def test_malformed_report_is_never_a_pass(self):
        for rid in ("r1", "r2"):
            with self.subTest(report=rid):
                self.assertEqual(self._event(rid, self.MALFORMED)["verdict"], FAIL)

    def test_counts_without_list_reruns_reviewer_free(self):
        # a FAIL status block with counts but no findings list: the free reviewer re-run, never a dev rework
        for name, counts, body in (
            ("risky 1", {"wrong": 0, "risky": 1, "nit": 0}, "- risky: pipeline/x.py:3 a finding"),
            ("nit 2", {"wrong": 0, "risky": 0, "nit": 2}, "- nit: pipeline/x.py:3 a finding"),
        ):
            with self.subTest(case=name):
                self.disp.reset_mock()
                first = self._event(name, _report("FAIL", _block("FAIL", counts=counts), body=body))
                self.assertEqual(first["verdict"], FAIL)
                self.assertIs(self._after([first]), self.disp.return_value)
                self.disp.assert_called_once_with(self.a, self.task, "r9", REVIEWER, free=True, mine=[first])


class NoFindingsKey(unittest.TestCase):
    def test_pass_with_zero_counts_keeps_verdict_and_marks(self):
        text = _report("PASS", _block("PASS", counts={"wrong": 0, "risky": 0, "nit": 0}), body="nothing to fix")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], PASS)
        marks = report_marks.record_marks(text, PASS)
        self.assertEqual(marks[MARK_COUNTS], {"wrong": 0, "risky": 0, "nit": 0})
        self.assertEqual(marks[MARK_FINDINGS_ERROR], "")

    def test_fail_with_wrong_count_keeps_verdict(self):
        text = _report("FAIL", _block("FAIL", counts={"wrong": 1, "risky": 0, "nit": 0}), body="- wrong: pipeline/x.py:3 off by one")
        self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)
        self.assertEqual(report_marks.record_marks(text, FAIL)[MARK_COUNTS], {"wrong": 1, "risky": 0, "nit": 0})


class AskNamesFindings(unittest.TestCase):
    def test_ask_names_the_findings_key_and_every_severity(self):
        self.assertIn("findings", STATUS_BLOCK_ASK)
        for severity in SEVERITIES:
            with self.subTest(severity=severity):
                self.assertIn(severity, STATUS_BLOCK_ASK)


class CountsAgainstList(unittest.TestCase):
    def test_a_fail_that_counts_a_wrong_finding_the_list_lacks_stays_fail(self):
        for counts in ("wrong 1, risky 0, nit 1", "wrong 0, risky 2, nit 1"):
            with self.subTest(counts=counts):
                text = _report("FAIL", _block("FAIL", findings=[_item("nit")])).replace("wrong 0, risky 0, nit 1", counts)
                self.assertEqual(verdicts.verdict(REVIEWER, text)[0], FAIL)
        self.assertEqual(verdicts.verdict(REVIEWER, _report("FAIL", _block("FAIL", findings=[_item("nit")]))), (PASS, FINDINGS_OVER_FAIL_REASON))

    def test_a_pass_that_counts_a_nit_without_a_valid_block_is_asked_again_like_a_missing_list(self):
        missing_list = verdicts.verdict(REVIEWER, _report("PASS", _block("PASS", counts={"wrong": 0, "risky": 0, "nit": 1})))
        for text in (_report("PASS", "{broken"), f"VERDICT: PASS\nwrong 0, risky 0, nit 1\n{NIT_LINE}\n"):
            with self.subTest(text=text):
                word, reason = verdicts.verdict(REVIEWER, text)
                self.assertEqual(word, missing_list[0])
                self.assertEqual(reason.split(":")[0], missing_list[1].split(":")[0])
        self.assertEqual(verdicts.verdict(REVIEWER, "VERDICT: PASS\nwrong 0, risky 0, nit 0\n")[0], PASS)


if __name__ == "__main__":
    unittest.main()
