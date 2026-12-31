"""Every brief of a role names the report command once and asks for no reply that a script would parse; the field list names every mark."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, briefs, briefs_webtest, entry_probe, examiner, phases, phases_test, plan_run, verdicts
from pipeline.backlog_file import parse_line
from pipeline.configuration import PASS, REPORT_WRITE_CMD, project, report_input_path
from pipeline.configuration.entry_flow import PAIRS_STEP
from pipeline.configuration.status_marks import MARK_VERDICT, STATUS_FENCE, STATUS_KEYS_TEXT
from pipeline.configuration.verdicts import AUDITORS, EXAMINER, FAIL, REVIEWER

AUDIT_CFG = {"audit_file": "AUDIT.md", "branch_release": "master", "branch_work": "dev", "repo": None}
ENTRY_LINE = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | from: demo"
AUDIT_FLAGS = {"ui": False, "effort": None, "why": ""}


def _entry():
    entry = parse_line(ENTRY_LINE)
    assert entry is not None
    return entry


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
                self.assertTrue(prompt.endswith("Then reply with exactly: REPORT x1"))

    def test_every_other_brief_names_the_report_command_once(self):
        task, spec = {"id": "task-1"}, audit_format.PromptSpec
        audits = {ag: audit_format.audit_prompt(self.a, AUDIT_CFG, AUDIT_FLAGS, False, spec("audit-x", ag, "", None)) for ag in AUDITORS if ag != EXAMINER}
        cfg = project(self.root)
        prompts = {
            **audits,
            "merger": phases.merge_prompt(self.a, "wave 1", ["x"]),
            "tester": phases_test._final_test_step(self.a, cfg, "task-1", "final-test", {PASS}, {PASS})["prompt"],
            "web-tester": phases_test._web_test_step(self.a, cfg, "task-1", "final-webtest", {PASS})["prompt"],
            "web-tester task": briefs_webtest.webtest_prompt(self.a, task, "r1"),
            "scout": briefs.research_prompt(self.a, task, "r1"),
            "examiner": examiner.exam_prompt(self.a, cfg, "audit-exam-L7", ""),
            "examiner pairs": examiner.exam_prompt(self.a, cfg, PAIRS_STEP, ""),
            "probe": entry_probe.probe_prompt(argparse.Namespace(dir=self.root, stage="s", feature="s"), cfg, _entry()),
            "planner": plan_run.build_prompt(argparse.Namespace(dir=self.root, feature="s", usage=""), "sonnet", "goal"),
        }
        for name, prompt in prompts.items():
            with self.subTest(brief=name):
                self.assertEqual(prompt.count(f"`{REPORT_WRITE_CMD}"), 1)
                self.assertNotRegex(prompt, r"(?i)your (reply|last message) is|no Write tool|first line .{0,12}`VERDICT|reply VERDICT")
                self.assertNotIn(f"```{STATUS_FENCE}", prompt)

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
        copied = "VERDICT: FAIL\n" + STATUS_KEYS_TEXT
        self.assertIsNone(verdicts.status_block(copied))
        self.assertEqual(verdicts.verdict(REVIEWER, copied)[0], FAIL)

    def test_ask_names_every_mark_key_and_shape(self):
        for key in (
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
                self.assertIn(key, STATUS_KEYS_TEXT)
        for shape in ('{"wrong": int, "risky": int, "nit": int}', '{"cause": str, "text": str}', '{"kind": str, "why": str}'):
            with self.subTest(shape=shape):
                self.assertIn(shape, STATUS_KEYS_TEXT)


if __name__ == "__main__":
    unittest.main()
