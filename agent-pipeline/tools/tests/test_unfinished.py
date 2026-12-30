"""A check that was not finished never counts as passed: a script turns CLEAN or PASS with an `unchecked` list around, and a session cut at its turn cap
goes to the stronger model or to the lead."""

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
from pipeline import claude, cli_orch, driver, steps_review
from pipeline.configuration import ORCH_LOG
from pipeline.configuration.step_texts import NO_REPORT_REASON
from pipeline.ctx import Ctx
from pipeline.run import Run

LEFT = ["the lock path"]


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
    def recorded(self, role, step, text) -> dict:
        """-> the report event of a session of ROLE in STEP that wrote TEXT."""
        log = self.work / ORCH_LOG
        log.write_text(json.dumps({"ev": "dispatch", "id": "a1", "task": step, "role": role, "agent": role}) + "\n", encoding="utf-8")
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
        self.assertEqual(self.recorded("reviewer", "task-1", report("FAIL", LEFT, found))["verdict"], "FAIL")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec", report("FIXES", LEFT))["verdict"], "FIXES")

    def test_the_list_counts_in_the_audit_file_when_the_reply_is_a_summary(self):
        (self.work / "audits" / "audit-sec.md").write_text(report("CLEAN", LEFT), encoding="utf-8")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec", "VERDICT: CLEAN\n")["verdict"], "ESCALATE")
        self.assertEqual(self.recorded("sec-auditor", "audit-sec-opus", "VERDICT: CLEAN\n")["verdict"], "CLEAN")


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
