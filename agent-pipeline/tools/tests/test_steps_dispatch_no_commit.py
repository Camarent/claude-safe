"""No-commit check: a lead's `retry --from review` after a reviewer FAIL reruns the reviewer on the same head; an auto retry or a retry before the FAIL does not."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps_dispatch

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
        return steps_dispatch._no_commit_ask(a, {"id": "t"}, mine)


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


if __name__ == "__main__":
    unittest.main()
