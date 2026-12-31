"""remit_split: the pure split of an auditor report (older files, open roadmap items, out-of-remit items) and its import-cycle freedom."""

import os
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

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


class PriorFindingTest(unittest.TestCase):
    """A re-audit that lists an unfixed finding of the report before it under a heading that never blocks."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.a = Namespace(dir=tmp.name, stage="s")
        self.audits = Path(tmp.name, WORK_DIR, "s", "audits")
        self.audits.mkdir(parents=True)
        self.prior("audit-arch", "- A1 high (ran): the import drops the last row of a file\n- should-fix: the export writes the header line twice\n")

    def prior(self, name, text):
        (self.audits / f"{name}.md").write_text(f"# r, b (abc1234)\nVERDICT: FIXES\n{text}", encoding="utf-8")

    def verdict(self, lines, step="audit-arch-2", heading=REAUDIT_OLDER_HEADING):
        body = f"# r, b (abc1234)\nVERDICT: FIXES\n{heading}\n{lines}\n"
        return remit_split.remit_verdict(self.a, {"role": "arch-auditor", "task": step}, FIXES, body)[0]

    def test_a_finding_of_the_report_before_it_still_blocks(self):
        for lines in (
            "- A1 high: rows are lost",
            "- high A1: rows are lost",
            "### A1 rows are lost\nSeverity: high",
            "- should-fix: The export writes the header line twice, still",
            "- should-fix: still open: the export writes the header line twice",
        ):
            with self.subTest(lines=lines):
                self.assertEqual(self.verdict(lines), FIXES)
                self.assertEqual(self.verdict(lines, heading=OFF_ENTRY_HEADING), FIXES)

    def test_a_new_finding_in_an_older_file_does_not_block(self):
        self.assertEqual(self.verdict("- A7 high: the parser reads a stale cache"), CLEAN)

    def test_the_third_audit_knows_the_first_report_and_not_what_never_blocked(self):
        self.prior("audit-arch-2", f"{REAUDIT_OLDER_HEADING}\n- A9 high: the parser reads a stale cache\n")
        self.assertEqual(self.verdict("- A1 high: rows are lost", step="audit-arch-3"), FIXES)
        self.assertEqual(self.verdict("- A9 high: the parser reads a stale cache", step="audit-arch-3"), CLEAN)


if __name__ == "__main__":
    unittest.main()
