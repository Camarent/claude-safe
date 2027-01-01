"""No-commit check: a lead's `retry --from review` after a reviewer FAIL reruns the reviewer on the same head; an auto retry or a retry before the FAIL does not."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch_cmds, steps_dispatch

SAME_HEAD = "x=aaa"
REVIEW_FAIL_EVENTS = [
    {"ev": "dispatch", "task": "t", "id": "r1", "role": "reviewer", "head": SAME_HEAD},
    {"ev": "report", "task": "t", "id": "r1", "role": "reviewer", "verdict": "FAIL", "file": "f.md"},
    {"ev": "dispatch", "task": "t", "id": "d2", "role": "dev", "model": "haiku"},
    {"ev": "report", "task": "t", "id": "d2", "role": "dev", "verdict": "DONE", "file": "d.md"},
]
RETRY_FROM_REVIEW = {"ev": "retry", "task": "t", "from": "review", "role": "reviewer", "note": ""}
AUTO_RETRY_FROM_REVIEW = {**RETRY_FROM_REVIEW, "auto": True}


def no_commit_ask(orch_events, mine):
    """-> the _no_commit_ask result for task t: the job HEAD is still SAME_HEAD, the events of the task are ORCH_EVENTS, its history MINE."""
    a = SimpleNamespace(stage="s", dir=".", orch_events=orch_events)
    with mock.patch.object(steps_dispatch, "job_heads", return_value=SAME_HEAD):
        return steps_dispatch.no_commit_ask(a, {"id": "t"}, mine)


class RetryFromReviewReruns(unittest.TestCase):
    def test_lead_retry_from_review_after_fail_reruns_reviewer(self):
        orch = [*REVIEW_FAIL_EVENTS, RETRY_FROM_REVIEW]
        self.assertIsNone(no_commit_ask(orch, REVIEW_FAIL_EVENTS))

    def test_fail_without_retry_from_review_still_asks(self):
        r = no_commit_ask(REVIEW_FAIL_EVENTS, REVIEW_FAIL_EVENTS)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("rework added no commit since reviewer FAIL r1", r["message"])

    def test_auto_retry_from_review_still_asks(self):
        orch = [*REVIEW_FAIL_EVENTS, AUTO_RETRY_FROM_REVIEW]
        self.assertEqual(no_commit_ask(orch, REVIEW_FAIL_EVENTS)["action"], "ask_main")

    def test_retry_from_review_before_the_fail_does_not_clear_it(self):
        orch = [RETRY_FROM_REVIEW, *REVIEW_FAIL_EVENTS]
        self.assertEqual(no_commit_ask(orch, REVIEW_FAIL_EVENTS)["action"], "ask_main")

    def test_ask_hint_names_retry_from_review(self):
        r = no_commit_ask(REVIEW_FAIL_EVENTS, REVIEW_FAIL_EVENTS)
        self.assertIn("--from review", r["message"])


class NoCommitAllowedTest(unittest.TestCase):
    """A task with `No-change: allowed` answered a reviewer FAIL without a commit, and the driver asked the lead for the commit the task may not have."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.task = Path(tmp.name, ".work", "s", "t.md")
        self.task.parent.mkdir(parents=True)
        self.task.write_text("# t: check the rule\nNo-change: allowed\n\nTest: x\nDone: y\n", encoding="utf-8")

    def ask(self, mine):
        a = SimpleNamespace(stage="s", dir=self.dir, orch_events=mine)
        with mock.patch.object(steps_dispatch, "job_heads", return_value=SAME_HEAD):
            return steps_dispatch.no_commit_ask(a, {"id": "t"}, mine)

    def test_the_answer_is_reviewed_once_and_a_second_fail_asks(self):
        self.assertIsNone(self.ask(REVIEW_FAIL_EVENTS))
        again = [{**e, "id": f"{e['id']}b"} for e in REVIEW_FAIL_EVENTS]
        self.assertEqual(self.ask([*REVIEW_FAIL_EVENTS, *again])["action"], "ask_main")

    def test_a_task_that_needs_a_change_still_asks(self):
        self.task.write_text("# t: fix the rule\n\nTest: x\nDone: y\n", encoding="utf-8")
        self.assertEqual(self.ask(REVIEW_FAIL_EVENTS)["action"], "ask_main")

    def test_the_second_review_is_told_that_no_commit_is_due(self):
        a = SimpleNamespace(stage="s", dir=self.dir, orch_events=REVIEW_FAIL_EVENTS)
        with (
            mock.patch.object(steps_dispatch, "job_heads", return_value=SAME_HEAD),
            mock.patch.object(steps_dispatch, "dispatch_task", return_value={"prompt": "review"}),
        ):
            prompt = steps_dispatch.disp_reviewer(a, {"id": "t"}, "r2", REVIEW_FAIL_EVENTS)["prompt"]
        self.assertIn("may end without a commit", prompt)
        self.assertIn("f.md", prompt)
        self.assertIn("d.md", prompt)

    def test_retry_verify_checks_a_job_without_a_commit(self):
        a = SimpleNamespace(stage="s", dir=self.dir, step="t")
        red: dict[str, str] = {}
        with (
            mock.patch.object(cli_orch_cmds, "_job_has_commits", return_value=False),
            mock.patch.object(cli_orch_cmds, "_checks_green", return_value=True) as checks,
            mock.patch.object(cli_orch_cmds.worktree_base, "live_job", return_value={"root": self.dir}),
        ):
            self.assertTrue(cli_orch_cmds._checks_for_verify(a, red))
            self.task.write_text("# t: fix the rule\n\nTest: x\nDone: y\n", encoding="utf-8")
            self.assertIsNone(cli_orch_cmds._checks_for_verify(a, red))
        checks.assert_called_once()
        self.assertIn("no job commit", red["why"])


if __name__ == "__main__":
    unittest.main()
