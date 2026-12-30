"""A reviewer FAIL whose only finding is a CHECK-ERROR line (the harness check did not run) is unclear: the auto retry runs the reviewer once more, then the lead is asked."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch_verdicts, steps, steps_history, verdicts
from pipeline.configuration.layout import SCOPE_WHY
from pipeline.configuration.step_texts import CHECK_ERROR_REASON, STUB_REASON
from pipeline.util import read_jsonl
from tests.support.task_gates import TASK, _SeqBase, dev, done, ev

COUNTS = "wrong 0, risky 0, nit 0"
CHECK = "CHECK-ERROR: scripts/dev.sh test could not start, the harness check did not run"
CRITERIA = "- C1 verdict parser: DONE\n- C2 routing: DONE\n"
REPORT = f"VERDICT: FAIL\n{COUNTS}\n{CHECK}\n{CRITERIA}ESCALATE: none"
D = {"role": "reviewer", "task": "task-1", "id": "a9", "agent": "reviewer"}


def check_error_event(i, path):
    """A reviewer FAIL report event with the CHECK-ERROR reason the verdict gave it."""
    return ev("report", id=i, role="reviewer", verdict="FAIL", reason=CHECK_ERROR_REASON, file=str(path))


def _next_after_scope_rerun(test, evs):
    """-> the next step after a retry from review: the scope check the retry dropped runs again first, then the reviewer."""
    test.a.orch_events = evs
    r = steps.next_step(test.a, TASK, steps_history.history(evs, TASK["id"]), "a9")
    if r is not None and r.get("why") == SCOPE_WHY:
        evs += [
            ev("dispatch", id="s2", agent="script", role="script", model=None, why=SCOPE_WHY, free=False),
            ev("report", id="s2", role="script", verdict="DONE", file="s.md"),
        ]
        test.a.orch_events = evs
        r = steps.next_step(test.a, TASK, steps_history.history(evs, TASK["id"]), "a9")
    return r


class CheckErrorVerdict(unittest.TestCase):
    def test_check_error_only_is_check_error_fail(self):
        v, reason = verdicts.verdict("reviewer", REPORT)
        self.assertEqual((v, reason), ("FAIL", CHECK_ERROR_REASON))
        self.assertTrue(verdicts.is_unclear(reason))

    def test_decoys_keep_the_old_result(self):
        decoys = {
            "nonzero wrong": REPORT.replace(COUNTS, "wrong 2, risky 0, nit 0"),
            "nonzero risky": REPORT.replace(COUNTS, "wrong 0, risky 1, nit 0"),
            "wrong bullet": REPORT + "\n- wrong: the loop is off by one",
            "cited bullet": REPORT + "\n- pipeline/x.py:12 off-by-one in the loop",
            "security escalate": REPORT.replace("ESCALATE: none", "ESCALATE: security: token leaks into the log"),
            "plan error": REPORT + "\nPLAN-ERROR: the task file names the wrong path",
            "spec conflict": REPORT + "\nSPEC-CONFLICT: the Done line contradicts the plan",
            "no check error": REPORT.replace(CHECK + "\n", ""),
            "bullet escalate": REPORT + "\n- ESCALATE: secrets",
            "bold escalate": REPORT + "\n**ESCALATE:** secrets",
            "numbered risky": REPORT + "\n1. risky: token logged",
            "prose cite": REPORT + "\nThe token is logged at pipeline/x.py:12",
            "criteria not done": REPORT + "\n- C2 routing: NOT DONE, no dev rework branch exists",
            "criteria not done, no colon": REPORT + "\n- C2 NOT DONE, no code",
            "criteria not done, dash": REPORT + "\n- C2 routing - NOT DONE",
        }
        for name, text in decoys.items():
            with self.subTest(name):
                self.assertEqual(verdicts.verdict("reviewer", text), ("FAIL", "report line"))

    def test_done_report_with_criterion_not_done_stays_fail(self):
        text = f"VERDICT: DONE\n{COUNTS}\n- C1 verdict parser: DONE\n- C2 routing: NOT DONE, no dev rework branch exists"
        v, _ = verdicts.verdict("reviewer", text)
        self.assertEqual(v, "FAIL")

    def test_done_report_with_colon_titled_criterion_not_done_stays_fail(self):
        text = f"VERDICT: DONE\n{COUNTS}\n- C1 verdict parser: DONE\n- C2 verdict parser: routing: NOT DONE, no test"
        self.assertEqual(verdicts.verdict("reviewer", text)[0], "FAIL")

    def test_done_report_with_an_open_criterion_in_any_form_stays_fail(self):
        for line in (
            "- C2 NOT DONE, no code",
            "2. C2 NOT DONE: tools/x.py has no test",
            "- C2 - NOT DONE",
            "- C2 (NOT DONE)",
            "- C2 routing **NOT DONE**",
            "- C2 done in part, NOT DONE: the test",
            "- No new literal: NOT DONE",
            "- C2 UNCLEAR",
        ):
            with self.subTest(line):
                self.assertEqual(verdicts.verdict("reviewer", f"VERDICT: DONE\n{COUNTS}\n- C1 parser: DONE\n{line}")[0], "FAIL")

    def test_done_report_with_history_not_done_stays_pass(self):
        text = f"VERDICT: DONE\n{COUNTS}\n- C1 verdict parser: DONE\n- C2 routing: done, was NOT DONE in round 1"
        self.assertEqual(verdicts.verdict("reviewer", text)[0], "PASS")

    def test_positive_controls_stay_check_error_only(self):
        controls = {
            "bold escalate none": REPORT.replace("ESCALATE: none", "**ESCALATE:** none"),
            "cited check error": REPORT.replace(CHECK, "CHECK-ERROR: pipeline/x.py:12 the harness check did not run"),
        }
        for name, text in controls.items():
            with self.subTest(name):
                self.assertEqual(verdicts.verdict("reviewer", text), ("FAIL", CHECK_ERROR_REASON))

    def test_escalate_none_is_not_a_security_line(self):
        self.assertEqual(verdicts.verdict("reviewer", REPORT)[1], CHECK_ERROR_REASON)

    def test_missing_note_asks_for_the_check_again(self):
        note = verdicts.missing_note("reviewer", CHECK_ERROR_REASON)
        self.assertIn("CHECK-ERROR", note)
        self.assertIn("job worktree", note)


class EscalateNoneVerdict(unittest.TestCase):
    """`ESCALATE: none` is no escalate for each escalate predicate; a real `ESCALATE: secret` decoy still is."""

    ZERO = f"VERDICT: ESCALATE\n{COUNTS}\nCriteria all DONE\nESCALATE: none"
    UNDEFINED = "VERDICT: ESCALATE\nCriteria all DONE\nESCALATE: none"
    SECRET = "ESCALATE: secret token logged"

    def test_zero_counts_with_escalate_none_pass_with_notes(self):
        v, reason = verdicts.verdict("reviewer", self.ZERO)
        self.assertEqual(v, "PASS")
        self.assertIn("escalate_downgraded", reason)

    def test_zero_counts_with_escalate_secret_stays_escalate(self):
        v, reason = verdicts.verdict("reviewer", self.ZERO.replace("ESCALATE: none", self.SECRET))
        self.assertEqual((v, reason), ("ESCALATE", "report line"))

    def test_undefined_escalate_with_escalate_none_is_unclear(self):
        self.assertEqual(verdicts.verdict("reviewer", self.UNDEFINED), ("FAIL", STUB_REASON))

    def test_undefined_escalate_with_escalate_secret_stays_escalate(self):
        v, reason = verdicts.verdict("reviewer", self.UNDEFINED.replace("ESCALATE: none", self.SECRET))
        self.assertEqual((v, reason), ("ESCALATE", "report line"))

    def test_no_verdict_line_with_escalate_none_is_no_escalate(self):
        v, _ = verdicts.verdict("reviewer", "Criteria all DONE\nESCALATE: none")
        self.assertNotEqual(v, "ESCALATE")

    def test_no_verdict_line_with_escalate_secret_stays_escalate(self):
        v, reason = verdicts.verdict("reviewer", "Criteria all DONE\n" + self.SECRET)
        self.assertEqual((v, reason), ("ESCALATE", "heuristic"))


class CheckErrorRouting(_SeqBase):
    def test_first_check_error_gets_one_auto_retry(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = os.path.join(tmp.name, "events.jsonl")
        self.assertTrue(cli_orch_verdicts.auto_retry(log, [], D, CHECK_ERROR_REASON))
        evs = [{"ev": "retry", "auto": True, "task": "task-1", "role": "reviewer"}]
        self.assertFalse(cli_orch_verdicts.auto_retry(log, evs, D, CHECK_ERROR_REASON))

    def test_first_check_error_reruns_the_reviewer(self):
        report = Path(self.d, "a9.md")
        report.write_text(REPORT, encoding="utf-8")
        retry = ev("retry", auto=True, role="reviewer", note="CHECK-ERROR re-run", **{"from": "review"})
        scope = [
            ev("dispatch", id="s1", agent="script", role="script", model=None, why=SCOPE_WHY, free=False),
            ev("report", id="s1", role="script", verdict="DONE", file="s.md"),
        ]
        evs = [
            dev("d1"),
            done("d1"),
            *scope,
            ev("dispatch", id="r1", agent="reviewer", role="reviewer", model="haiku", why=None, free=False),
            check_error_event("r1", report),
            retry,
        ]
        self.cfg(gates=[], prereview=False)  # the scope list ran; no task gate or local pre-review before the reviewer
        r = _next_after_scope_rerun(self, evs)
        if r is None:
            self.fail("the first CHECK-ERROR report after the auto retry dispatched nothing")
        self.assertEqual(self.who(r)[1], "reviewer")
        self.assertNotEqual(r["action"], "ask_main")

    def test_stub_auto_retry_does_not_use_up_the_check_error_rerun(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = os.path.join(tmp.name, "events.jsonl")
        self.assertTrue(cli_orch_verdicts.auto_retry(log, [], D, STUB_REASON))
        self.assertTrue(cli_orch_verdicts.auto_retry(log, read_jsonl(log), D, CHECK_ERROR_REASON))
        rerun = read_jsonl(log)[-1]
        self.assertFalse(cli_orch_verdicts.auto_retry(log, read_jsonl(log), D, CHECK_ERROR_REASON))
        report = Path(self.d, "a9.md")
        report.write_text(REPORT, encoding="utf-8")
        evs = [
            dev("d1"),
            done("d1"),
            ev("dispatch", id="s1", agent="script", role="script", model=None, why=SCOPE_WHY, free=False),
            ev("report", id="s1", role="script", verdict="DONE", file="s.md"),
            ev("dispatch", id="r1", agent="reviewer", role="reviewer", model="haiku", why=None, free=False),
            check_error_event("r1", report),
            rerun,
        ]
        self.cfg(gates=[], prereview=False)
        r = _next_after_scope_rerun(self, evs)
        if r is None:
            self.fail("the first CHECK-ERROR report after a STUB auto retry dispatched nothing")
        self.assertNotEqual(r["action"], "ask_main")
        self.assertEqual(self.who(r)[1], "reviewer")

    def test_second_check_error_asks_the_lead(self):
        report = Path(self.d, "a9.md")
        report.write_text(REPORT, encoding="utf-8")
        mine = [
            dev("d1"),
            done("d1"),
            ev("dispatch", id="r1", agent="reviewer", role="reviewer", model="haiku", why=None, free=False),
            check_error_event("r1", report),
        ]
        self.a.orch_events = mine
        s = steps_history.TaskState(self.a, TASK, mine)
        r = steps._after_reviewer(self.a, TASK, mine, "a9", s, mine[-1])
        if r is None:
            self.fail("the second CHECK-ERROR report dispatched nothing")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("harness", r["message"])
        self.assertIn(str(report), r["message"])
        self.assertNotEqual(r.get("role"), "dev")


if __name__ == "__main__":
    unittest.main()
