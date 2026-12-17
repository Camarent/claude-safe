"""pr_body.build: reviewer output that a worker wrote into a stage record (VERDICT, REPORT id, SPEC-CONFLICT, the counts line) stays out of the PR body; decoys that only mention the words stay."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_body

STAGE = "feat/one"
PHASE_STAGE = "feat/phases/02-b"
REVIEWER_LINES = ("VERDICT: DONE", "REPORT a200 files changed", "SPEC-CONFLICT: Done contradicts Plan", "wrong 0, risky 0, nit 0")


def _jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], check=True, capture_output=True)


class ReviewerTextTest(unittest.TestCase):
    def setUp(self):
        self.a_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.a_dir, ignore_errors=True)
        self.w = os.path.join(self.a_dir, ".work", STAGE)
        os.makedirs(self.w)

    def write_plan(self, goal_lines):
        _write(os.path.join(self.a_dir, ".work", "feat", "Plan.md"), "# Feature\n## Goal\n" + "\n".join(goal_lines) + "\n## Phases\n")

    def test_reviewer_lines_in_plan_goal_stay_out_of_summary(self):
        self.write_plan(["ship the body", *REVIEWER_LINES])
        _write(os.path.join(self.a_dir, ".work", "feat", "phases", "02-b", "TASKS.md"), "- task-1 first thing - review: wave W1\n")
        body = pr_body.build(self.a_dir, PHASE_STAGE)
        self.assertIn("## Summary\nship the body\n- first thing", body)
        for line in REVIEWER_LINES:
            self.assertNotIn(line, body)

    def test_reviewer_lines_in_skip_note_stay_out_of_follow_ups(self):
        _write(os.path.join(self.w, "TASKS.md"), "Goal: ship\n- task-1 first thing - review: wave W1\n")
        note = "ran out of time\n" + "\n".join(REVIEWER_LINES)
        _jsonl(os.path.join(self.w, "orch.jsonl"), [{"ev": "skip", "task": "task-1", "timed_out": True, "note": note}])
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## Follow-ups\nSKIPPED: ran out of time", body)
        for line in REVIEWER_LINES:
            self.assertNotIn(line, body)

    def test_decoy_effect_and_ordinary_summary_survive(self):
        _write(os.path.join(self.a_dir, "pipeline.json"), json.dumps({"branch_release": "main"}))
        _git(self.a_dir, "init", "-q", "-b", "main")
        _write(os.path.join(self.a_dir, "CHANGELOG.md"), "# Changelog\n\n## [Unreleased]\n\n- old line\n")
        _git(self.a_dir, "add", "-A")
        _git(self.a_dir, "commit", "-q", "-m", "base")
        _git(self.a_dir, "checkout", "-q", "-b", "work")
        _write(
            os.path.join(self.a_dir, "CHANGELOG.md"),
            "# Changelog\n\n## [Unreleased]\n\n- old line\n- fix the verdict parser for skips\n",
        )
        _git(self.a_dir, "commit", "-q", "-am", "feat: decoy")
        _write(os.path.join(self.w, "TASKS.md"), "Goal: ordinary goal\n- task-1 first thing - review: wave W1\n")
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## Summary\nordinary goal\n- first thing", body)
        self.assertIn("## User-visible effects\n- fix the verdict parser for skips", body)

    def test_markup_wrapped_reviewer_lines_are_dropped(self):
        for line in REVIEWER_LINES:
            head, colon, tail = line.partition(":")
            bold_split = f"- **{head}{colon}**{tail}" if colon else f"- **{line}**"
            for text in (f"- {line}", f"* {line}", f"1. {line}", f"**{line}**", f"> {line}", f"`{line}`", f"- **{line}**", bold_split):
                with self.subTest(text=text):
                    self.assertEqual(pr_body._record_text(text), "")

    def test_multi_marker_reviewer_line_dropped_and_decoy_kept(self):
        decoy = "- > 1. add the verdict parser"
        text = "\n".join([f"- > **{REVIEWER_LINES[0]}**", "* - " + REVIEWER_LINES[1], "> - **1. " + REVIEWER_LINES[3] + "**", decoy])
        self.assertEqual(pr_body._record_text(text), decoy)

    def test_plain_bullets_and_mid_sentence_mentions_survive_unchanged(self):
        decoys = ["- add the verdict parser", "  * keep the report id", "the reviewer writes VERDICT: DONE last", "> wrong 0 is the rubric"]
        text = "\n".join(decoys)
        self.assertEqual(pr_body._record_text(text), text)

    def test_text_of_only_reviewer_lines_leaves_section_not_recorded(self):
        self.write_plan(list(REVIEWER_LINES))
        phase_dir = os.path.join(self.a_dir, ".work", "feat", "phases", "02-b")
        _write(os.path.join(phase_dir, "TASKS.md"), "Goal: \n")
        _jsonl(os.path.join(phase_dir, "orch.jsonl"), [{"ev": "skip", "task": "task-1", "timed_out": True, "note": "\n".join(REVIEWER_LINES)}])
        body = pr_body.build(self.a_dir, PHASE_STAGE)
        self.assertIn("## Summary\nnot recorded", body)
        self.assertIn("## Follow-ups\nnot recorded", body)
        for line in REVIEWER_LINES:
            self.assertNotIn(line, body)
