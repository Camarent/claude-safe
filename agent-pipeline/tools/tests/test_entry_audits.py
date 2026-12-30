"""The audits of a feature made from backlog entries: their brief holds the entries, a finding outside them goes to the backlog, and a cost budget ends them."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, audit_limits, claude, driver
from pipeline.configuration import BACKLOG_NOTES_PATH, project
from pipeline.remit_split import older_split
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


class OffEntryBacklogTest(EntryStage, unittest.TestCase):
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
