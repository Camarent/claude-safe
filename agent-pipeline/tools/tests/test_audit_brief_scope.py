"""Stage audit briefs: sec and arch name the diff slice files and the newest findings file, and bound what they run."""

import argparse
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format
from pipeline.configuration import AUDIT_RAW_FINDINGS_GLOB
from tests.support.tmpdirs import tracked_mkdtemp

CFG = {"audit_file": "AUDIT.md", "branch_release": "master", "branch_work": "dev", "repo": None}
FLAGS = {"ui": False, "effort": None, "why": ""}
RUN_BOUNDARY_TEXT = "run no test suite, no gate and no mutation copy"
SLICE_SENTENCE = "The stage diff is cut into slice files"


def write_file(path: str, text: str = "x\n") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


class StageAuditBriefTest(unittest.TestCase):
    def setUp(self):
        self.run_dir = tracked_mkdtemp()
        self.a = argparse.Namespace(dir=self.run_dir, stage="f", branch=None)
        self.audits = os.path.join(self.run_dir, ".work", "f", "audits")

    def prompt(self, ag: str, findings: str = "") -> str:
        return audit_format.audit_prompt(self.a, CFG, FLAGS, True, audit_format.PromptSpec("arch", ag, "", None, findings=findings))

    def test_slice_files_are_named_and_git_diff_is_dropped(self):
        write_file(os.path.join(self.audits, "audit-diff-01.patch"))
        write_file(os.path.join(self.audits, "audit-diff-02.patch"))
        text = self.prompt("sec-auditor")
        self.assertIn(SLICE_SENTENCE, text)
        self.assertIn("`.work/f/audits/audit-diff-01.patch`, `.work/f/audits/audit-diff-02.patch`", text)
        self.assertIn("instead of running `git diff`", text)

    def test_no_slice_file_leaves_the_sentence_out(self):
        os.makedirs(self.audits)
        self.assertNotIn(SLICE_SENTENCE, self.prompt("arch-auditor"))

    def test_other_auditors_get_no_slice_sentence_even_with_slices(self):
        write_file(os.path.join(self.audits, "audit-diff-01.patch"))
        self.assertNotIn(SLICE_SENTENCE, self.prompt("ux-reviewer"))

    def test_newest_findings_file_is_named_by_path(self):
        repo = os.path.join(self.run_dir, "repo")
        older = write_file(os.path.join(repo, ".audits", "raw", "20260101-old-findings.json"))
        newer = write_file(os.path.join(repo, ".audits", "raw", "20260102-new-findings.json"))
        os.utime(older, (1_000_000, 1_000_000))
        os.utime(newer, (2_000_000, 2_000_000))
        found = audit_format.newest_findings(self.a, repo)
        self.assertEqual(found, os.path.join("repo", ".audits", "raw", "20260102-new-findings.json"))
        self.assertIn(f"read `{found}` only through", self.prompt("sec-auditor", findings=found))

    def test_no_findings_file_keeps_the_generic_wording(self):
        repo = os.path.join(self.run_dir, "repo")
        os.makedirs(repo)
        self.assertEqual(audit_format.newest_findings(self.a, repo), "")
        text = self.prompt("sec-auditor", findings="")
        self.assertIn(f"read {AUDIT_RAW_FINDINGS_GLOB} only through", text)

    def test_stage_auditors_are_bounded_to_the_run_boundary(self):
        for ag in ("sec-auditor", "arch-auditor"):
            with self.subTest(ag=ag):
                text = self.prompt(ag)
                self.assertIn(RUN_BOUNDARY_TEXT, text)
                self.assertIn("a missing test is a finding", text)
                self.assertIn("Run coverage only when AUDIT.md names a coverage command, once.", text)

    def test_no_coverage_run_when_a_project_gate_measures_it(self):
        for key, cmd in (("gates", "make coverage"), ("gates_final", "scripts/dev.sh cov --cov-xml coverage.xml")):
            with self.subTest(key):
                cfg = {**CFG, key: [{"name": "g", "cmd": cmd}]}
                text = audit_format.audit_prompt(self.a, cfg, FLAGS, True, audit_format.PromptSpec("arch", "arch-auditor", "", None, findings=""))
                self.assertIn(f"Run no coverage: the project gate `{cmd}` measures it", text)
                self.assertNotIn("Run coverage only when", text)

    def test_stage_auditors_are_told_to_batch_reads_and_searches(self):
        for ag in ("sec-auditor", "arch-auditor"):
            with self.subTest(ag=ag):
                text = self.prompt(ag)
                self.assertIn("Read all the slice files in one message", text)
                self.assertIn("send independent searches together", text)

    def test_run_boundary_is_not_given_to_the_ux_reviewer(self):
        self.assertNotIn(RUN_BOUNDARY_TEXT, self.prompt("ux-reviewer"))


if __name__ == "__main__":
    unittest.main()
