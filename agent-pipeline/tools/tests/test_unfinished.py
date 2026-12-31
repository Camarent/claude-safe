"""A check that its turn cap stopped never counts as passed: a script turns CLEAN or PASS with an `unchecked` list around when the session reached the turn
warning, and a session cut at its cap goes to the stronger model or to the lead. Below the warning the list is information."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import claude, cli_orch, driver, session_totals, steps_review
from pipeline.configuration import ORCH_LOG
from pipeline.configuration.step_texts import NO_REPORT_REASON
from pipeline.configuration.turn_limits import EV_TURN_LIMIT
from pipeline.ctx import Ctx
from pipeline.run import Run

LEFT = ["the lock path"]
SAMPLED = ["tool hits beyond the top 8", "browser test bodies not read"]  # normal limits of a finished audit, listed though no cap stopped it


def report(word, unchecked=None, text="") -> str:
    """-> a report with the verdict WORD, the body TEXT and a status block with the UNCHECKED list (None: no such key)."""
    fields = {"verdict": word} | ({} if unchecked is None else {"unchecked": unchecked})
    return f"VERDICT: {word}\n{text}\n```json status\n{json.dumps(fields)}\n```\n"


class StageCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.work = Path(self.root, ".work", "s")
        for name in ("reports", "audits"):
            (self.work / name).mkdir(parents=True)
        Path(self.root, "pipeline.json").write_text(json.dumps({"gates": [], "gate": False}), encoding="utf-8")
        self.report = self.work / "reports" / "report-a1.md"


class LeftLineTest(StageCase):
    def recorded(self, role, step, text, limit_of="a1") -> dict:
        """-> the report event of a session of ROLE in STEP that wrote TEXT; LIMIT_OF: the dispatch that reached its turn warning."""
        log = self.work / ORCH_LOG
        rows = [{"ev": "dispatch", "id": "a1", "task": step, "role": role, "agent": role}, {"ev": EV_TURN_LIMIT, "id": limit_of}]
        log.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.report.write_text(text, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(SimpleNamespace(dir=self.root, stage="s", id="a1", text=None, replace=False, override=False))
        return [e for e in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if e["ev"] == "report"][-1]

    def test_a_pass_with_work_left_is_no_pass(self):
        for role, step, said, verdict in (
            ("reviewer", "task-1", "PASS", "ESCALATE"),
            ("sec-auditor", "audit-sec", "CLEAN", "ESCALATE"),
            ("sec-auditor", "audit-sec-opus", "CLEAN", "BLOCKED"),
            ("arch-auditor", "audit-arch-2", "CLEAN", "BLOCKED"),
            ("ux-reviewer", "audit-ux", "CLEAN", "BLOCKED"),
            ("freshness-auditor", "audit-fresh", "CLEAN", "BLOCKED"),
        ):
            with self.subTest(step):
                got = self.recorded(role, step, report(said, LEFT))
                self.assertEqual(got["verdict"], verdict)
                self.assertIn("the lock path", got["reason"])

    def test_below_the_turn_warning_the_list_is_information(self):
        for role, step, said in (
            ("arch-auditor", "audit-arch-3", "CLEAN"),
            ("sec-auditor", "audit-sec", "CLEAN"),
            ("ux-reviewer", "audit-ux", "CLEAN"),
            ("reviewer", "task-1", "PASS"),
        ):
            with self.subTest(step):
                got = self.recorded(role, step, report(said, SAMPLED), limit_of="a0")  # another session's limit says nothing about this one
                self.assertEqual((got["verdict"], got["unchecked"]), (said, SAMPLED))
                self.assertNotIn("unfinished", got)

    def test_the_audit_file_of_a_summary_reply_is_information_too(self):
        (self.work / "audits" / "audit-arch-3.md").write_text(report("CLEAN", SAMPLED), encoding="utf-8")
        got = self.recorded("arch-auditor", "audit-arch-3", "VERDICT: CLEAN (nits only)\n", limit_of="a0")
        self.assertEqual((got["verdict"], got["unchecked"]), ("CLEAN", SAMPLED))

    def test_only_the_list_in_the_status_block_counts(self):
        quoted = "NOT CHECKED: no language server\n```\nNOT CHECKED: x\n```\n## NOT CHECKED: (none)\n1. `NOT CHECKED: y`"
        for unchecked in (None, [], ["", " "]):
            with self.subTest(unchecked):
                self.assertEqual(self.recorded("sec-auditor", "audit-sec", report("CLEAN", unchecked, quoted))["verdict"], "CLEAN")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec", f"VERDICT: CLEAN\n{quoted}\n")["verdict"], "CLEAN")

    def test_a_slip_in_the_json_never_hides_what_is_left(self):
        for unchecked in ("the lock path", ["the lock path", 3], {"what": "the lock path"}):
            with self.subTest(unchecked):
                self.assertEqual(self.recorded("sec-auditor", "audit-sec", report("CLEAN", unchecked))["verdict"], "ESCALATE")
        cut = report("CLEAN", LEFT).replace("]}", "]")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec", cut)["verdict"], "ESCALATE")

    def test_a_reviewer_that_escalates_for_work_left_keeps_its_verdict(self):
        self.assertEqual(self.recorded("reviewer", "task-1", report("ESCALATE", LEFT))["verdict"], "ESCALATE")

    def test_a_defect_that_was_found_stays_the_verdict(self):
        found = "wrong 1, risky 0, nit 0\n- wrong: a.any:3 off by one"
        got = self.recorded("reviewer", "task-1", report("FAIL", LEFT, found))
        self.assertEqual((got["verdict"], got["unfinished"]), ("FAIL", True))
        self.assertEqual(self.recorded("sec-auditor", "audit-sec", report("FIXES", LEFT))["verdict"], "FIXES")

    def test_the_list_counts_in_the_audit_file_when_the_reply_is_a_summary(self):
        (self.work / "audits" / "audit-sec.md").write_text(report("CLEAN", LEFT), encoding="utf-8")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec", "VERDICT: CLEAN\n")["verdict"], "ESCALATE")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec-opus", "VERDICT: CLEAN\n")["verdict"], "CLEAN")


class TurnLimitTest(StageCase):
    def limits(self, answers=0, role="arch-auditor", **used) -> list[dict]:
        """-> the turn limit events after a session of ROLE with ANSWERS model answers in its transcript (0: it left none) and the usage USED."""
        log = self.work / ORCH_LOG
        log.write_text("", encoding="utf-8")
        projects = Path(self.root, "projects")
        (projects / "p").mkdir(parents=True, exist_ok=True)
        rows = [{"type": "assistant", "message": {"id": f"m{i}", "content": []}} for i in range(answers)]
        (projects / "p" / "5e55.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        usage = {**claude.usage({}), "result": "VERDICT: CLEAN", "sid": "5e55" if answers else "", **used}
        c = Ctx(Run(stage="s", dir=self.root, session=lambda *_a, **_k: usage))
        fakes: dict[str, Any] = {
            "orch": lambda *a, **k: {"verdict": "CLEAN"},
            "review_begin": lambda *a: "",
            "review_reset": lambda *a: "",
            "session_cwd": lambda *a: self.root,
        }
        with mock.patch.multiple(driver, **fakes), mock.patch.object(session_totals, "CLAUDE_PROJECTS_DIR", str(projects)):
            driver.run_one(c, {"id": "a1", "agent": role, "role": role, "model": "haiku", "prompt": "BRIEF", "task": "audit-arch-3"})
        return [e for e in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if e["ev"] == EV_TURN_LIMIT]

    def test_the_answers_of_the_session_decide_and_not_the_turns_claude_reports(self):
        for answers, turns, cap, reached in ((10, 27, 60, False), (20, 122, 40, False), (30, 90, 40, False), (31, 31, 40, True), (40, 40, 40, True)):
            with self.subTest(answers=answers, cap=cap):  # at the 30th of 40 answers the warning follows only when the session goes on
                self.assertEqual(bool(self.limits(answers, turns=turns, turn_cap=cap)), reached)

    def test_a_cut_session_and_one_that_cannot_be_counted_reached_the_limit(self):
        for role in ("arch-auditor", "reviewer"):
            with self.subTest(role):
                self.assertEqual([e["id"] for e in self.limits(5, role, turn_cap=40, cap_hit=True)], ["a1"])
                self.assertEqual([e["id"] for e in self.limits(0, role, turn_cap=40)], ["a1"])  # a hung or stopped session names no transcript

    def test_a_session_without_a_turn_cap_never_reaches_one(self):
        self.assertEqual(self.limits(500, turns=500), [])  # no cap in its usage: a Vibe run, or a setting of 0
        self.assertEqual(self.limits(0, "reviewer", provider="vibe", turns=39), [])


class CutSessionTest(StageCase):
    def report_of(self, role, step, **used) -> str:
        """-> the report the driver leaves for a session of ROLE in STEP that ended with the usage USED and wrote none."""
        usage = {**claude.usage({}), "result": "", "error": True, "turn_cap": 40, **used}
        c = Ctx(Run(stage="s", dir=self.root, session=lambda *_a, **_k: usage))
        fakes: dict[str, Any] = {
            "orch": lambda *a, **k: {"verdict": "BLOCKED"},
            "review_begin": lambda *a: "",
            "review_reset": lambda *a: "",
            "session_cwd": lambda *a: self.root,
        }
        self.report.unlink(missing_ok=True)
        with mock.patch.multiple(driver, **fakes), contextlib.redirect_stderr(io.StringIO()):
            driver.run_one(c, {"id": "a1", "agent": role, "role": role, "model": "sonnet", "prompt": "BRIEF", "task": step})
        return self.report.read_text(encoding="utf-8")

    def test_a_first_audit_cut_at_its_cap_goes_to_the_rerun(self):
        for role, step in (("sec-auditor", "audit-sec"), ("arch-auditor", "audit-arch")):
            with self.subTest(step):
                text = self.report_of(role, step, cap_hit=True)
                self.assertTrue(text.startswith("VERDICT: ESCALATE\n"), text)
                self.assertIn("cap of 40 turns", text)
                self.assertFalse((self.work / "audits" / f"{step}.md").exists())  # the rerun writes that file

    def test_no_other_cut_or_failed_session_escalates(self):
        for role, step, used in (
            ("sec-auditor", "audit-sec", {}),
            ("sec-auditor", "audit-sec-opus", {"cap_hit": True}),
            ("arch-auditor", "audit-arch-2", {"cap_hit": True}),
            ("ux-reviewer", "audit-ux", {"cap_hit": True}),
            ("reviewer", "task-1", {"cap_hit": True}),
        ):
            with self.subTest(step=step, used=used):
                self.assertEqual(self.report_of(role, step, **used), "")

    def test_a_second_review_without_a_report_asks_the_lead_and_never_the_dev(self):
        self.report.write_text("", encoding="utf-8")
        last = {"id": "a1", "ev": "report", "role": "reviewer", "verdict": "FAIL", "reason": NO_REPORT_REASON, "file": str(self.report)}
        disp = mock.Mock(return_value={"action": "dispatch", "role": "dev"})
        deps = steps_review.ReviewerDeps(disp, 0, mock.Mock())
        a = SimpleNamespace(dir=self.root, stage="s")
        got = steps_review.after_reviewer(a, {"id": "task-1"}, [last], "a2", SimpleNamespace(rounds=1), last, deps) or {}
        self.assertEqual(got.get("action"), "ask_main")
        self.assertIn("reviewer_max_turns", got["message"])
        disp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
