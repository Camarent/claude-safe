"""The briefs ask for the report fields: a role that writes its report gets the cs-report call, merger, auditor and research briefs carry STATUS_BLOCK_ASK, and the ask's example cannot loosen a report's verdict."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, briefs, phases, verdicts
from pipeline.configuration import PASS, REPORT_WRITE_CMD, report_input_path
from pipeline.configuration.status_marks import MARK_VERDICT, STATUS_BLOCK_ASK, STATUS_KEYS_TEXT
from pipeline.configuration.verdicts import FAIL, REVIEWER

AUDIT_CFG = {"audit_file": "AUDIT.md", "branch_release": "master", "branch_work": "dev", "repo": None}
AUDIT_FLAGS = {"ui": False, "effort": None, "why": ""}


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


def _block(**fields) -> str:
    """A report tail holding one status block with FIELDS, as the brief asks for it."""
    return "\n```json status\n" + json.dumps(fields) + "\n```\n"


class StatusBlockAskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="report-marks-briefs-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)
        self.stage = "s"
        self.task_file = os.path.join(self.root, ".work", self.stage, "task-1.md")
        os.makedirs(os.path.dirname(self.task_file))
        with open(self.task_file, "w", encoding="utf-8") as f:
            f.write("Predicted paths: x.py\nPattern: x.py:1\nTest: true\n")
        self.a = _Run(self.stage, self.root)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        job = mock.patch("pipeline.briefs.job_info", return_value=None)
        job.start()
        self.addCleanup(job.stop)

    def _prompt(self, role):
        return briefs.prompt_for(self.a, {"id": "task-1"}, role, None, "x1")

    def test_dev_and_reviewer_briefs_name_the_report_command_once(self):
        for role, words in (("dev", "DONE|ESCALATE|BLOCKED"), ("reviewer", "PASS|FAIL|ESCALATE")):
            with self.subTest(role=role):
                prompt = self._prompt(role)
                self.assertEqual(prompt.count(f"`{REPORT_WRITE_CMD}`"), 1)
                self.assertNotIn("<<", prompt)  # Claude Code refuses a heredoc that holds a brace, a quote or a backslash in the wrong place
                self.assertIn(report_input_path(os.path.join(self.root, ".work", self.stage, "reports", "report-x1.md")), prompt)
                self.assertIn(f"the key verdict ({words})", prompt)
                self.assertEqual(prompt.count(STATUS_KEYS_TEXT), 1)
                self.assertNotIn(STATUS_BLOCK_ASK, prompt)
                self.assertTrue(prompt.endswith("Then reply with exactly: REPORT x1"))

    def test_merger_brief_asks_for_status_block(self):
        self.assertIn(STATUS_BLOCK_ASK, phases.merge_prompt(self.a, "wave 1", ["x"]))

    def test_auditor_brief_asks_for_status_block(self):
        prompt = audit_format.audit_prompt(self.a, AUDIT_CFG, AUDIT_FLAGS, False, audit_format.PromptSpec("arch", "sec-auditor", "", None))
        self.assertIn(STATUS_BLOCK_ASK, prompt)

    def test_research_brief_asks_for_status_block(self):
        task = {"id": "task-1"}
        self.assertIn(STATUS_BLOCK_ASK, briefs.research_prompt(self.a, task, "r1"))

    def test_ask_block_copied_into_report_keeps_text_verdict(self):
        # the ask's shape (block verdict = the VERDICT word) copied into a report: a well-formed block parses
        matching = "VERDICT: PASS\nwrong 0, risky 0, nit 0\n" + _block(verdict=PASS, counts={"wrong": 0, "risky": 0, "nit": 0})
        block = verdicts.status_block(matching)
        self.assertIsNotNone(block)
        self.assertEqual((block or {}).get(MARK_VERDICT), PASS)
        # a block that disagrees with the text cannot loosen a FAIL: the text verdict stays FAIL
        mismatched = "VERDICT: FAIL\nwrong 1, risky 0, nit 0\n" + _block(verdict=PASS, counts={"wrong": 0, "risky": 0, "nit": 0})
        block = verdicts.status_block(mismatched)
        self.assertIsNotNone(block)
        self.assertEqual((block or {}).get(MARK_VERDICT), PASS)
        self.assertEqual(verdicts.verdict(REVIEWER, mismatched)[0], FAIL)
        # the ask itself, copied unchanged into a report, holds no block and keeps the text verdict
        copied = "VERDICT: FAIL\n" + STATUS_BLOCK_ASK
        self.assertIsNone(verdicts.status_block(copied))
        self.assertEqual(verdicts.verdict(REVIEWER, copied)[0], FAIL)

    def test_ask_names_every_mark_key_and_shape(self):
        for key in (
            "verdict",
            "counts",
            "plan_error",
            "spec_conflict",
            "plan_gap",
            "no_fix",
            "exact_fix",
            "need",
            "check_error",
            "nit_only",
            "gates_line",
            "escalate_reason",
            "gate",
            "local_down",
            "gap_tasks",
            "retro",
            "diff_sha",
        ):
            with self.subTest(key=key):
                self.assertIn(key, STATUS_BLOCK_ASK)
        for shape in ('{"wrong": int, "risky": int, "nit": int}', '{"cause": str, "text": str}', '{"kind": str, "why": str}'):
            with self.subTest(shape=shape):
                self.assertIn(shape, STATUS_BLOCK_ASK)


if __name__ == "__main__":
    unittest.main()
