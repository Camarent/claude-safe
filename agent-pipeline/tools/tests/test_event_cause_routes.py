"""E1 gate and routing log read the cause field of a dispatch event; the why text is the fallback for events without it."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import e1, routing_log
from pipeline.configuration import (
    CAUSE_E1A,
    CAUSE_OTHER,
    CAUSE_TEST_RUN,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_CAUSE_KEY,
    FAIL,
    HAIKU_DEV_TRIES,
    MODEL_HAIKU,
    MODEL_SONNET,
)


def dispatch(sid, role, model=MODEL_HAIKU, why=None, cause=None, task="T1"):
    """Synthetic dispatch event; CAUSE is stamped in the cause field only when given (an old event has none)."""
    d = {"ev": EV_DISPATCH, "id": sid, "role": role, "model": model, "why": why, "task": task}
    if cause is not None:
        d[EVENT_CAUSE_KEY] = cause
    return d


def report(sid, role, verdict):
    """Synthetic report event of step SID."""
    return {"ev": EV_REPORT, "id": sid, "role": role, "verdict": verdict, "file": ""}


class SonnetRouteStickyTest(unittest.TestCase):
    def test_cause_field_keeps_route_when_why_is_reworded(self):
        mine = [dispatch("d1", "dev", MODEL_SONNET, why="reworded text", cause=CAUSE_E1A)]
        self.assertEqual(e1.e1_event("dev", mine), "b")

    def test_absent_cause_field_reads_the_e1_why(self):
        mine = [dispatch("d1", "dev", MODEL_SONNET, why="E1(a) gate stayed red")]
        self.assertEqual(e1.e1_event("dev", mine), "b")

    def test_e1_letter_in_the_middle_of_why_is_logged_but_not_sticky(self):
        d = dispatch("d1", "dev", MODEL_SONNET, why="note: E1(a) was mentioned")
        self.assertIsNone(e1.e1_event("dev", [d]))
        self.assertEqual(routing_log.unlogged_routes([d]), [])

    def test_retry_whose_cause_field_is_other_is_not_sticky_despite_e1_why(self):
        mine = [dispatch("d1", "dev", MODEL_SONNET, why="E1(a) gate stayed red", cause=CAUSE_OTHER)]
        self.assertIsNone(e1.e1_event("dev", mine))


class RedGateByCauseTest(unittest.TestCase):
    def test_test_run_cause_field_counts_red_reports_with_reworded_why(self):
        mine = []
        for i in range(HAIKU_DEV_TRIES):
            mine.append(dispatch(f"t{i}", "script", why="reworded", cause=CAUSE_TEST_RUN))
            mine.append(report(f"t{i}", "script", FAIL))
        self.assertEqual(e1.e1_event("dev", mine), "a")

    def test_test_run_why_without_cause_field_counts_red_reports(self):
        mine = []
        for i in range(HAIKU_DEV_TRIES):
            mine.append(dispatch(f"t{i}", "script", why="test run: Test lines"))
            mine.append(report(f"t{i}", "script", FAIL))
        self.assertEqual(e1.e1_event("dev", mine), "a")


class OffRuleByCauseTest(unittest.TestCase):
    def test_e1a_cause_field_with_reworded_why_is_off_rule(self):
        d = dispatch("d1", "dev", MODEL_SONNET, why="reworded text", cause=CAUSE_E1A)
        self.assertEqual(routing_log.off_rule([d]), [d])


if __name__ == "__main__":
    unittest.main()
