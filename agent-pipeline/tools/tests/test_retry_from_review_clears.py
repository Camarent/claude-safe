"""`retry --from review` after a dev BLOCKED report: the driver reads the dev as DONE on its existing result, so the old BLOCKED does not win. A plain retry still resets the whole task."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import TEST_RUN_WHY
from pipeline.step_state import task_step
from pipeline.steps_history import history
from tests.support.task_gates import TASK, dev, done, ev, gate, gate_rep


def blocked_dev(i):
    return ev("report", id=i, role="dev", verdict="BLOCKED", file="d.md")


def review_retry():
    return ev("retry", note="retry of task-1", **{"from": "review"})


def plain_retry():
    return ev("retry", note="retry of task-1")


def script_test_run(i):
    return ev("dispatch", id=i, agent="script", role="script", model=None, why=TEST_RUN_WHY)


def script_test_run_rep(i, verdict):
    return ev("report", id=i, role="script", verdict=verdict, file="t.md")


def dev_verdicts(evs):
    return [e["verdict"] for e in history(evs, TASK["id"]) if e["ev"] == "report" and e["role"] == "dev"]


class RetryFromReviewClearsBlockedTest(unittest.TestCase):
    def test_dev_blocked_is_not_the_last_dev_verdict_after_retry_from_review(self):
        # arrange: dev BLOCKED, then the lead retries from the review step
        evs = [dev("a1"), blocked_dev("a1"), review_retry()]
        # act / assert: the dev's events survive the retry and the BLOCKED report reads as DONE
        self.assertEqual(dev_verdicts(evs), ["DONE"])

    def test_step_state_shows_dev_done_after_retry_from_review(self):
        # arrange / act: the same log, read by the status line of the driver
        step = task_step([dev("a1"), blocked_dev("a1"), review_retry()], TASK["id"])
        # assert: the status is at the dev's kept result, not reset and not BLOCKED
        self.assertEqual(step.step, "dev")
        self.assertNotIn("BLOCKED", step.line)

    def test_red_gate_run_is_not_kept_after_retry_from_review(self):
        # arrange: dev DONE, red task gates, then the lead retries from the review step
        evs = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "FAIL"), review_retry()]
        # act / assert: the dev's events stay, the red script step goes, so it runs again
        self.assertEqual([e["id"] for e in history(evs, TASK["id"])], ["a1", "a1"])

    def test_green_gate_run_is_dropped_after_retry_from_review(self):
        # arrange: dev DONE, green task gates, then the lead retries from the review step
        evs = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "DONE"), review_retry()]
        # act / assert: the green gate run goes too, so the driver reruns it on the rebased head
        self.assertEqual([e["id"] for e in history(evs, TASK["id"])], ["a1", "a1"])

    def test_test_run_is_dropped_after_retry_from_review(self):
        # arrange: dev DONE, green test run, then the lead retries from the review step
        evs = [dev("a1"), done("a1"), script_test_run("a2"), script_test_run_rep("a2", "DONE"), review_retry()]
        # act / assert: the test-run events go, the dev's events stay
        self.assertEqual([e["id"] for e in history(evs, TASK["id"])], ["a1", "a1"])

    def test_plain_retry_still_resets_the_whole_task(self):
        # decoy: a plain retry (no --from) drops every earlier event of the task
        evs = [dev("a1"), blocked_dev("a1"), plain_retry()]
        self.assertEqual(history(evs, TASK["id"]), [])


if __name__ == "__main__":
    unittest.main()
