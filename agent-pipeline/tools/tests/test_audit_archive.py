"""Stage audit archive: the driver copies a sec or arch stage report into the audit history and indexes it once; the brief says so."""

import argparse
import logging
import os
import sys
import unittest
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format
from pipeline.audit_archive import archive_stage_report
from pipeline.configuration import AUDIT_HISTORY_DIR, AUDIT_HISTORY_INDEX
from tests.support.tmpdirs import tracked_mkdtemp

CFG = {"audit_file": "AUDIT.md", "branch_release": "master", "branch_work": "dev", "repo": None}
FLAGS = {"ui": False, "effort": None, "why": ""}
WHEN = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
HEADER = "# sec-auditor, dev (abcdef1234)\n\nfindings\n"


class StageArchiveTest(unittest.TestCase):
    def setUp(self):
        self.stage_dir = tracked_mkdtemp()
        self.audit_dir = tracked_mkdtemp()
        self.report = os.path.join(self.stage_dir, "audits", "audit-sec.md")
        os.makedirs(os.path.dirname(self.report))
        with open(self.report, "w", encoding="utf-8") as fh:
            fh.write(HEADER)
        self.history = os.path.join(self.audit_dir, AUDIT_HISTORY_DIR)
        self.index = os.path.join(self.history, AUDIT_HISTORY_INDEX)

    def archive(self, agent="sec-auditor", task="audit-sec", stage_dir=None, verdict="PASS", audit_dir=None):
        return archive_stage_report(agent, stage_dir or self.stage_dir, task, "S1", verdict, audit_dir or (lambda: self.audit_dir), WHEN)

    def index_lines(self):
        with open(self.index, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_c1_archives_report_named_by_date_sha_and_kind(self):
        path = self.archive()
        archived = os.path.join(self.history, "2026-12-24-abcdef1-sec.md")
        self.assertEqual(path, archived)
        with open(archived, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), HEADER)
        self.assertEqual(self.index_lines(), ["- 2026-12-24 sec-auditor S1 abcdef1234 PASS 2026-12-24-abcdef1-sec.md"])

    def test_c1_report_without_header_sha_is_not_archived(self):
        with open(self.report, "w", encoding="utf-8") as fh:
            fh.write("# sec-auditor, dev\n\nno sha here\n")
        self.assertIsNone(self.archive())
        self.assertFalse(os.path.exists(self.history))

    def test_c2_second_call_for_same_report_adds_no_index_line(self):
        self.assertIsNotNone(self.archive())
        self.assertIsNotNone(self.archive())
        self.assertEqual(len(self.index_lines()), 1)

    def test_c2_escalation_rerun_takes_newest_verdict_and_report(self):
        path = self.archive(verdict="ESCALATE")
        with open(self.report, "w", encoding="utf-8") as fh:
            fh.write("# sec-auditor, dev (abcdef1234)\n\nrerun findings\n")
        self.assertEqual(self.archive(verdict="PASS"), path)
        self.assertEqual(self.index_lines(), ["- 2026-12-24 sec-auditor S1 abcdef1234 PASS 2026-12-24-abcdef1-sec.md"])
        with open(os.path.join(self.history, "2026-12-24-abcdef1-sec.md"), encoding="utf-8") as fh:
            self.assertIn("rerun findings", fh.read())

    def test_c2_unterminated_last_index_line_is_not_glued_to_the_new_entry(self):
        os.makedirs(self.history)
        with open(self.index, "w", encoding="utf-8") as fh:
            fh.write("- hand-written first line\n- hand-written last line")
        self.archive(verdict="ESCALATE")
        with open(self.report, "w", encoding="utf-8") as fh:
            fh.write("# sec-auditor, dev (abcdef1234)\n\nrerun findings\n")
        self.archive(verdict="PASS")
        lines = self.index_lines()
        self.assertEqual(lines[0], "- hand-written first line")
        self.assertEqual(lines[1], "- hand-written last line")
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[2], "- 2026-12-24 sec-auditor S1 abcdef1234 PASS 2026-12-24-abcdef1-sec.md")

    def test_c2_only_stage_auditors_are_archived(self):
        self.assertIsNone(self.archive(agent="dev-agent"))
        self.assertFalse(os.path.exists(self.history))

    def test_c3_oserror_is_logged_and_swallowed(self):
        with open(self.history, "w", encoding="utf-8") as fh:  # the history folder is a file: writing into it fails
            fh.write("not a folder\n")
        with self.assertLogs(level=logging.ERROR) as logs:
            self.assertIsNone(self.archive())
        self.assertIn("swallowed", logs.output[0])

    def test_c3_missing_run_dir_while_finding_audit_dir_is_swallowed(self):
        missing = os.path.join(self.audit_dir, "no-such-run")
        with self.assertLogs(level=logging.ERROR) as logs:
            self.assertIsNone(self.archive(audit_dir=lambda: os.listdir(missing) and self.audit_dir))
        self.assertIn("swallowed", logs.output[0])
        self.assertFalse(os.path.exists(self.history))

    def test_c4_agent_files_say_stage_audits_do_not_touch_history(self):
        clause = "Stage audit: do not read or write history reports or the index; write only the stage report."
        agents = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")
        for name in ("sec-auditor.md", "arch-auditor.md"):
            with open(os.path.join(agents, name), encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn(clause, text, name)
            self.assertLess(text.index(clause), text.index("Read LATEST.md"), name)

    def test_c4_stage_auditor_brief_says_the_driver_archives(self):
        a = argparse.Namespace(dir=self.stage_dir, stage="S1", branch=None)
        prompt = audit_format.audit_prompt(a, CFG, FLAGS, True, audit_format.PromptSpec("audit-sec", "sec-auditor", "", None))
        self.assertIn("The driver archives this report into the audit history", prompt)
        self.assertIn("do not read or write history reports or the index", prompt)
        ux = audit_format.audit_prompt(a, CFG, FLAGS, True, audit_format.PromptSpec("audit-ux", "ux-reviewer", "", None))
        self.assertNotIn("The driver archives", ux)


if __name__ == "__main__":
    unittest.main()
