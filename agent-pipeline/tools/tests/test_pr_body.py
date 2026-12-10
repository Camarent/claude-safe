"""pr_body.build: the generated PR body of a stage folder (goal, outcomes, gates, audits, cost, follow-ups); no machine path, `not recorded` when a record is missing."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_body

STAGE = "feat/one"


# Built from parts so the public-words scan does not flag the probe itself.
HOME_PROBE = "/" + "home" + "/"


def _jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.a_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.a_dir, ignore_errors=True)
        self.w = os.path.join(self.a_dir, ".work", STAGE)
        os.makedirs(self.w)

    def write_full_stage(self):
        with open(os.path.join(self.w, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("# Stage: feat/one\nGoal: ship the body\n## Tasks\n- task-1 first thing - review: wave W1\n- task-2 second - review: wave W1\n")
        _jsonl(
            os.path.join(self.w, "orch.jsonl"),
            [
                {"ev": "report", "task": "task-1", "role": "dev", "verdict": "DONE"},
                {"ev": "report", "task": "task-2", "role": "dev", "verdict": "FAIL"},
                {"ev": "report", "task": "task-1", "role": "sec-auditor", "verdict": "CLEAN"},
                {"ev": "skip", "task": "task-2", "timed_out": True, "note": "ran out of time"},
            ],
        )
        _jsonl(
            os.path.join(self.w, "metrics.jsonl"),
            [
                {"ev": "gate_cmd", "gate": "pytest -q", "rc": 1},
                {"ev": "gate_cmd", "gate": "pytest -q", "rc": 0},
                {"ev": "gate_cmd", "gate": "ruff check", "rc": 1},
                {"ev": "session", "cost_usd": 0.25},
                {"ev": "session", "cost_usd": 0.5},
            ],
        )

    def test_body_has_goal_outcomes_gates_audits_cost_and_follow_ups(self):
        self.write_full_stage()
        body = pr_body.build(self.a_dir, STAGE)
        for line in (
            "ship the body",
            "- task-1 first thing: DONE",
            "- task-2 second: FAIL",
            "- `pytest -q`: green (2 runs, 1 red)",
            "- `ruff check`: red (rc 1)",
            "- sec-auditor on task-1: CLEAN",
            "0.7500 USD over 2 session(s)",
            "SKIPPED task-2: ran out of time",
        ):
            self.assertIn(line, body)

    def test_body_holds_no_machine_path(self):
        self.write_full_stage()
        body = pr_body.build(self.a_dir, STAGE)
        self.assertNotIn(HOME_PROBE, body)
        self.assertNotIn(self.a_dir, body)

    def test_missing_records_read_not_recorded(self):
        body = pr_body.build(self.a_dir, "feat/none")
        self.assertGreaterEqual(body.count(pr_body.NOT_RECORDED), 5)
        self.assertNotIn(HOME_PROBE, body)

    def test_missing_audit_and_cost_files_do_not_crash(self):
        with open(os.path.join(self.w, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("Goal: only the tasks\n- task-a lone - review: wave W1\n")
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("- task-a lone: not recorded", body)
        self.assertIn("## Audits\nnot recorded", body)
        self.assertIn("## Cost\nnot recorded", body)
