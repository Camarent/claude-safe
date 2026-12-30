"""The audits of a feature made from backlog entries: their brief holds the entries, a finding outside them goes to the backlog, and a cost budget ends them."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, audit_limits, claude, driver
from pipeline.configuration import BACKLOG_NOTES_PATH, project
from pipeline.ctx import Ctx
from pipeline.entry_leftovers import security_findings
from pipeline.remit_split import older_split
from pipeline.run import Run
from pipeline.verdicts import is_unclear, verdict
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import L7, EntryStage

OFF = "## Outside the entries (not blocking)"
FINDING = "high tools/other.py main: an empty list ends with rc 0"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class AuditBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        folder = Path(self.root, ".work", "f", "feedback")
        folder.mkdir(parents=True)
        (folder / "entries.md").write_text(L7 + "\n", encoding="utf-8")
        self.setting()

    def setting(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps(values), encoding="utf-8")

    def brief(self, agent):
        a = argparse.Namespace(dir=self.root, stage="f")
        return audit_format.audit_prompt(a, project(self.root), {}, True, audit_format.PromptSpec("audit-x", agent, "", None, False))

    def test_the_brief_holds_the_entries_and_allows_a_single_test(self):
        for agent in ("arch-auditor", "sec-auditor"):
            with self.subTest(agent):
                brief = self.brief(agent)
                self.assertIn(L7, brief)
                self.assertIn(OFF, brief)
                self.assertIn("one test file at a time", brief)
                self.assertIn("run no test suite", brief)

    def test_without_the_setting_the_entries_stay_out(self):
        self.setting(entry_briefs=False)
        self.assertNotIn(L7, self.brief("arch-auditor"))

    def test_a_cost_budget_replaces_the_turn_cap(self):
        turns, budget = audit_limits.auditor_limits(project(self.root), "audit-sec")
        self.assertEqual((turns, budget), (0, 2.5))
        self.assertEqual(audit_limits.auditor_limits(project(self.root), "audit-sec-opus")[1], 6.0)
        args = claude.with_budget(claude.claude_args("sec-auditor", "sonnet", None, "brief", run_dir=self.root, max_turns=turns), budget)
        self.assertNotIn("--max-turns", args)
        self.assertEqual(claude.max_budget_of(args), 2.5)

    def test_a_session_that_reached_its_budget_says_so(self):
        used = {**claude.usage({"subtype": "error_max_budget_usd", "is_error": True}), "budget": 2.5}
        self.assertEqual(driver.session_end_reason(used), "cost budget 2.5 USD")

    def test_a_finding_outside_the_entries_never_counts_as_blocking(self):
        text = f"VERDICT: FIXES\n## Findings\n- high store.py save: loses rows\n{OFF}\n- {FINDING}\n## Notes\n- x\n"
        severe, off = older_split(text)
        self.assertEqual((len(severe), len(off)), (1, 1))

    def test_only_the_audit_that_covers_security_is_told_that_its_findings_block(self):
        a = argparse.Namespace(dir=self.root, stage="f")
        self.assertIn("The exception: this audit covers security", audit_format._entries_clause(a, True))
        self.assertNotIn("The exception", audit_format._entries_clause(a))
        self.setting(off_entry_security_blocks=False)
        self.assertNotIn("The exception", audit_format._entries_clause(a, True))

    def test_the_brief_names_the_budget_and_what_to_do_before_it_ends(self):
        brief = self.brief("sec-auditor")
        self.assertIn("cost budget of 2.5 USD", brief)
        self.assertIn("answer ESCALATE and name them", brief)
        self.setting(auditor_max_budget_usd=0)
        self.assertNotIn("cost budget", self.brief("sec-auditor"))

    def test_the_arch_auditor_file_lets_the_entries_in(self):
        text = Path(__file__).parents[2].joinpath("agents", "arch-auditor.md").read_text(encoding="utf-8")
        remit = next(line for line in text.splitlines() if line.startswith("Remit:"))
        self.assertIn("backlog entries", remit)
        self.assertNotIn("Raise nothing outside it", remit)


class BudgetStopTest(unittest.TestCase):
    def test_a_first_audit_goes_to_the_larger_rerun_and_the_rest_to_the_lead(self):
        for step, role, word in (
            ("audit-sec", "sec-auditor", "ESCALATE"),
            ("audit-arch-opus", "arch-auditor", "BLOCKED"),
            ("audit-arch-2", "arch-auditor", "BLOCKED"),
            ("audit-exam-L7", "examiner", "BLOCKED"),
        ):
            with self.subTest(step):
                text = audit_limits.budget_report(step, role, 2.5)
                self.assertTrue(text.startswith(f"VERDICT: {word}\n"), text)
                self.assertFalse(is_unclear(verdict(role, text)[1]), text)

    def test_the_driver_reports_a_session_cut_at_its_budget(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name, ".work", "s")
        folder.mkdir(parents=True)
        Path(tmp.name, "pipeline.json").write_text("{}", encoding="utf-8")
        used = {**claude.usage({"subtype": "error_max_budget_usd", "is_error": True}), "budget": 2.5}
        c = Ctx(Run(stage="s", dir=tmp.name, session=lambda *_a, **_k: used))
        with mock.patch.object(driver, "orch", return_value={"verdict": "ESCALATE"}):
            driver.run_one(c, {"id": "a1", "agent": "sec-auditor", "role": "sec-auditor", "model": "sonnet", "prompt": "p", "task": "audit-sec"})
        self.assertTrue(next(folder.rglob("report-a1.md")).read_text(encoding="utf-8").startswith("VERDICT: ESCALATE\ncost budget 2.5 USD"))
        self.assertEqual(list(folder.rglob("audit-sec.md")), [])


class OffEntryBacklogTest(EntryStage, unittest.TestCase):
    def security(self, line, word="FIXES", **setting):
        """The sec audit answers WORD with LINE outside the entries. -> its recorded report, and the backlog text."""
        self.setting(sec_audit_paths=[], **setting)
        got = self.answer(self.to_audits()["audit-sec"], f"VERDICT: {word}\n{OFF}\n- {line}\n")
        backlog = Path(self.d, BACKLOG_NOTES_PATH)
        return got["verdict"], backlog.read_text(encoding="utf-8") if backlog.exists() else ""

    def test_a_critical_or_high_security_finding_blocks_whatever_the_verdict_line_says(self):
        for word in ("FIXES", "CLEAN"):
            with self.subTest(word):
                verdict, backlog = self.security("critical tools/up.py save: a path with .. leaves the folder", word)
                self.assertEqual(verdict, "FIXES")
                self.assertNotIn("tools/up.py", backlog)
            self.doCleanups()
            self.setUp()

    def test_a_security_finding_without_a_severity_blocks_too(self):
        self.assertEqual(self.security("tools/up.py save: a path with .. leaves the folder")[0], "FIXES")

    def test_a_finding_that_starts_like_none_is_read(self):
        self.assertEqual(self.security("nonexistent check of the upload path, critical")[0], "FIXES")

    def test_a_small_security_finding_goes_to_the_backlog(self):
        verdict, backlog = self.security("medium tools/up.py save: no limit on a high count")
        self.assertEqual(verdict, "CLEAN")
        self.assertIn("tools/up.py", backlog)

    def test_the_setting_lets_a_critical_one_go_to_the_backlog(self):
        verdict, backlog = self.security("critical tools/up.py save: x", off_entry_security_blocks=False)
        self.assertEqual(verdict, "CLEAN")
        self.assertIn("tools/up.py", backlog)

    def test_an_arch_audit_covers_security_when_no_sec_audit_ran(self):
        d, body = {"role": "arch-auditor", "task": "audit-arch"}, f"VERDICT: CLEAN\n{OFF}\n- high tools/up.py: x\n"
        sec = [{"ev": "dispatch", "role": "sec-auditor"}]
        self.assertEqual(security_findings(self.d, f"{self.d}/.work/s", d, body, []), ["high tools/up.py: x"])
        self.assertEqual(security_findings(self.d, f"{self.d}/.work/s", d, body, sec), [])

    def test_the_backlog_gets_the_finding_and_no_fix_round_starts(self):
        steps = self.to_audits()
        path = Path(self.d, ".work/s/audits/audit-arch.md")
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"VERDICT: FIXES\n{OFF}\n- {FINDING}\n- none in docs\n", encoding="utf-8")
        got = self.answer(steps["audit-arch"], f"VERDICT: FIXES\n{OFF}\n- {FINDING}\n")
        self.assertEqual(got["verdict"], "CLEAN", got)
        text = Path(self.d, BACKLOG_NOTES_PATH).read_text(encoding="utf-8")
        self.assertEqual(text.count("tools/other.py main"), 1)
        self.assertIn("audit-arch.md", text)


if __name__ == "__main__":
    unittest.main()
