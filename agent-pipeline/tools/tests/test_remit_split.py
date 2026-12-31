"""remit_split: the pure split of an auditor report (older files, open roadmap items, out-of-remit items) and its import-cycle freedom."""

import json
import os
import subprocess
import sys
import unittest
from argparse import Namespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import remit_split
from pipeline.configuration import PLAN_FILE, REAUDIT_OLDER_HEADING, WORK_DIR
from pipeline.configuration.entry_flow import OFF_ENTRY_HEADING
from pipeline.configuration.verdicts import CLEAN, FIXES

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = ["- cmd: x -> ok (secrets)", "- cmd: y -> ok (ux)"]
OLDER_ONLY = f"# r, b (abc1234)\n{REAUDIT_OLDER_HEADING}\n- should-fix: old file wrong\n## Other\n"


class RemitSplitTest(unittest.TestCase):
    def test_older_only_body_is_ignored_when_no_severe_line(self):
        d = {"role": "sec-auditor"}
        self.assertEqual(remit_split._older_only(d, FIXES, OLDER_ONLY), ["- should-fix: old file wrong"])

    def test_older_only_body_with_severe_line_yields_nothing(self):
        d = {"role": "sec-auditor"}
        body = OLDER_ONLY + "- FAIL: broken now\n"
        self.assertEqual(remit_split._older_only(d, FIXES, body), [])

    def test_roadmap_body_lists_open_roadmap_item(self):
        report = "- should-fix: old module wrong\n"
        listed, severe = remit_split.roadmap_split(report, "- [ ] old module wrong\n")
        self.assertEqual(listed, ["- should-fix: old module wrong"])
        self.assertEqual(severe, ["- should-fix: old module wrong"])

    def test_out_of_remit_body_is_ignored(self):
        report = "- FAIL: cmd: y -> ok (ux) broken\n- should-fix: other thing\n"
        ignored, severe = remit_split.out_of_remit_split(report, ITEMS, ["secrets"])
        self.assertEqual(ignored, ["- FAIL: cmd: y -> ok (ux) broken"])
        self.assertEqual(severe, ["- should-fix: other thing"])

    def test_plan_rel_phase_stage_uses_feature_plan(self):
        self.assertEqual(remit_split.plan_rel("F/phases/01-x"), os.path.join(WORK_DIR, "F", PLAN_FILE))

    def test_plan_rel_short_stage_uses_its_own_plan(self):
        self.assertEqual(remit_split.plan_rel("F/phases"), os.path.join(WORK_DIR, "F/phases", PLAN_FILE))

    def test_checklist_items_reads_acceptance_section_only(self):
        text = "## Acceptance checklist\n- cmd: a\n## Notes\n- not an item\n"
        self.assertEqual(remit_split.checklist_items(text), ["- cmd: a"])

    def test_import_does_not_load_audit_phases_or_cli_orch(self):
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import pipeline.remit_split as r; "
            "print('pipeline.audit_phases' in sys.modules, 'pipeline.cli_orch' in sys.modules, r.older_split is not None)"
        )
        out = subprocess.run([sys.executable, "-I", "-c", code, TOOLS], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "False False True")


class ListedFindingTest(unittest.TestCase):
    """A re-audit whose severe lines all stand under a heading that never blocks, and the findings its status block lists as blocking."""

    def verdict(self, lines, *ids, heading=REAUDIT_OLDER_HEADING, asked=()):
        found = [{"id": i, "severity": "risky", "file": "a.py", "line": 1, "text": "rows are lost"} for i in ids]
        block = f"```json status\n{json.dumps({'verdict': FIXES, 'findings': found})}\n```\n"
        body = f"# r, b (abc1234)\nVERDICT: FIXES\nsummary, W1 again\n{heading}\n{lines}\n{block}"
        a = Namespace(dir="/nowhere", stage="s")
        return remit_split.remit_verdict(a, {"role": "arch-auditor", "task": "audit-arch-2", "findings_asked": asked}, FIXES, body)[0]

    def test_a_finding_of_an_older_file_does_not_block(self):
        for heading in (REAUDIT_OLDER_HEADING, OFF_ENTRY_HEADING):
            with self.subTest(heading=heading):
                self.assertEqual(self.verdict("- A7 medium: the parser reads a stale cache", "A7", heading=heading), CLEAN)
        self.assertEqual(self.verdict("- high: the parser reads a stale cache"), CLEAN)

    def test_after_a_report_without_ids_every_finding_blocks(self):
        for asked in ([{"id": "ALL"}], None):  # None: a re-audit an older version started
            with self.subTest(asked=asked):
                self.assertEqual(self.verdict("- A7 medium: the parser reads a stale cache", "A7", asked=asked), FIXES)

    def test_a_listed_finding_named_elsewhere_or_nowhere_blocks(self):
        for ids in (("W1",), ("A7", "W1"), ("A9",), ("A70",)):
            with self.subTest(ids=ids):
                self.assertEqual(self.verdict("- A7 high: the parser reads a stale cache", *ids), FIXES)


if __name__ == "__main__":
    unittest.main()
