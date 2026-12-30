"""Event links: the answers field of a dispatch names the report it reacts to; the readers pair by that id and fall back to position without it."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import event_links
from pipeline.configuration import (
    BLOCKED,
    CAUSE_ESCALATION_GATE,
    CAUSE_TEST_RUN,
    DEV,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_ANSWERS_KEY,
    FAIL,
    ORCH_LOG,
    PASS,
    REVIEWER,
)
from tests.orch_harness import PhaseHarness


def disp(i, role, task="t", answers=None, cause=None):
    """A dispatch event; `answers` is set only when given (None leaves the key absent)."""
    e = {"ev": EV_DISPATCH, "id": i, "task": task, "role": role}
    if answers is not None:
        e[EVENT_ANSWERS_KEY] = answers
    if cause is not None:
        e["cause"] = cause
    return e


def rep(i, role, verdict, task="t"):
    """A report event: its id is the id of its dispatch."""
    return {"ev": EV_REPORT, "id": i, "task": task, "role": role, "verdict": verdict}


class TestAnswersOf(unittest.TestCase):
    def test_str_gives_tuple_and_empty_gives_empty(self):
        self.assertEqual(event_links.answers_of({EVENT_ANSWERS_KEY: "r1"}), ("r1",))
        self.assertEqual(event_links.answers_of({EVENT_ANSWERS_KEY: ""}), ())

    def test_list_of_str_gives_tuple(self):
        self.assertEqual(event_links.answers_of({EVENT_ANSWERS_KEY: ["a", "b"]}), ("a", "b"))

    def test_absent_or_other_type_gives_none_without_raising(self):
        self.assertIsNone(event_links.answers_of({}))
        self.assertIsNone(event_links.answers_of({EVENT_ANSWERS_KEY: 5}))
        self.assertIsNone(event_links.answers_of({EVENT_ANSWERS_KEY: ["a", 3]}))


class TestReactsTo(unittest.TestCase):
    def test_walks_two_hops_to_report(self):
        full = [disp("d1", DEV, answers="r0"), disp("d2", REVIEWER, answers="d1")]
        self.assertTrue(event_links.reacts_to(full, full[1], "r0"))

    def test_chain_ends_on_empty_unknown_or_repeated_id(self):
        full = [disp("a", DEV, answers="b"), disp("b", DEV, answers="a")]
        self.assertFalse(event_links.reacts_to(full, disp("x", DEV, answers=""), "r"))
        self.assertFalse(event_links.reacts_to(full, disp("x", DEV, answers="unknown"), "r"))
        self.assertFalse(event_links.reacts_to(full, full[0], "r"))

    def test_link_without_key_gives_none(self):
        full = [disp("d1", DEV), disp("d2", REVIEWER, answers="d1")]
        self.assertIsNone(event_links.reacts_to(full, full[1], "r9"))


class TestReviewerBefore(unittest.TestCase):
    def test_key_beats_position(self):
        # position reads the nearest FAIL (rx); the key reads the report the dev dispatch reacts to (rv1)
        full = [disp("rv1", REVIEWER, answers=""), rep("rv1", REVIEWER, FAIL), rep("rx", REVIEWER, FAIL), disp("dv2", DEV, answers="rv1")]
        dev = rep("dv2", DEV, DONE)
        mine = full[:]
        mine.insert(3, dev)
        self.assertEqual(event_links.reviewer_before(mine, mine, dev)["id"], "rv1")

    def test_walks_past_other_role_on_chain(self):
        full = [
            disp("rv1", REVIEWER, answers=""),
            rep("rv1", REVIEWER, FAIL),
            disp("dv1", DEV, answers="rv1"),
            rep("dv1", DEV, DONE),
            disp("dv2", DEV, answers="dv1"),
        ]
        dev = rep("dv2", DEV, DONE)
        self.assertEqual(event_links.reviewer_before(full, full, dev)["id"], "rv1")

    def test_retry_cut_reviewer_reports_give_none(self):
        full = [disp("rv1", REVIEWER, answers=""), rep("rv1", REVIEWER, FAIL), disp("dv2", DEV, answers="rv1")]
        dev = rep("dv2", DEV, DONE)
        mine = [dev]  # the reviewer reports are cut from mine
        self.assertIsNone(event_links.reviewer_before(full, mine, dev))

    def test_backlog_pass_on_chain_gives_none_not_the_older_fail(self):
        # fallback path: the dev dispatch has no usable key, so the nearest reviewer report before the dev report (the PASS) ends the read
        mine = [
            disp("rv1", REVIEWER, answers=""),
            rep("rv1", REVIEWER, FAIL),
            disp("rv2", REVIEWER, answers="rv1"),
            rep("rv2", REVIEWER, PASS),
            disp("dv2", DEV),
            rep("dv2", DEV, DONE),
        ]
        dev = mine[-1]
        self.assertIsNone(event_links.reviewer_before(mine, mine, dev))

    def test_chain_walks_past_later_pass_to_the_fail(self):
        full = [
            disp("rv1", REVIEWER, answers=""),
            rep("rv1", REVIEWER, FAIL),
            disp("rv2", REVIEWER, answers="rv1"),
            rep("rv2", REVIEWER, PASS),
            disp("dv2", DEV, answers="rv2"),
        ]
        dev = rep("dv2", DEV, BLOCKED)
        self.assertEqual(event_links.reviewer_before(full, full, dev)["id"], "rv1")

    def test_probed_log_without_key_gives_none_after_a_pass(self):
        mine = [
            disp("rv1", REVIEWER),
            rep("rv1", REVIEWER, FAIL),
            disp("rv2", REVIEWER),
            rep("rv2", REVIEWER, PASS),
            disp("dv1", DEV),
            rep("dv1", DEV, BLOCKED),
        ]
        dev = rep("dv1", DEV, BLOCKED)
        self.assertIsNone(event_links.reviewer_before(mine, mine, dev))

    def test_replan_escalate_is_found_by_key(self):
        full = [disp("re1", REVIEWER, answers=""), rep("re1", REVIEWER, ESCALATE), disp("dv2", DEV, answers="re1")]
        dev = rep("dv2", DEV, DONE)
        self.assertEqual(event_links.reviewer_before(full, full, dev)["id"], "re1")

    def test_reordered_wave_other_task_events_do_not_count(self):
        full = [
            disp("rv1", REVIEWER, answers="", task="a"),
            rep("rv1", REVIEWER, FAIL, task="a"),
            rep("ox", REVIEWER, FAIL, task="b"),
            disp("dv2", DEV, answers="rv1", task="a"),
        ]
        dev = rep("dv2", DEV, DONE, task="a")
        mine = [full[0], full[1], full[3], dev]
        self.assertEqual(event_links.reviewer_before(full, mine, dev)["id"], "rv1")

    def test_key_absent_gives_position_result(self):
        full = [rep("rv1", REVIEWER, FAIL), rep("rx", REVIEWER, FAIL), disp("dv2", DEV), rep("dv2", DEV, DONE)]
        dev = full[3]
        self.assertEqual(event_links.reviewer_before(full, full, dev)["id"], "rx")

    def test_non_str_value_falls_back_without_raising(self):
        full = [rep("rv1", REVIEWER, FAIL), disp("dv2", DEV, answers=7), rep("dv2", DEV, DONE)]
        dev = full[2]
        self.assertEqual(event_links.reviewer_before(full, full, dev)["id"], "rv1")


class TestGateDispatch(unittest.TestCase):
    def test_key_beats_position(self):
        failure = rep("rf", DEV, FAIL)
        mine = [
            failure,
            disp("g1", DEV, answers="x", cause=CAUSE_ESCALATION_GATE),
            disp("g2", DEV, answers="rf", cause=CAUSE_ESCALATION_GATE),
        ]
        self.assertEqual(event_links.gate_dispatch(mine, failure)["id"], "g2")

    def test_key_absent_counts_after_failure_only(self):
        failure = rep("rf", DEV, FAIL)
        mine = [disp("gb", DEV, cause=CAUSE_ESCALATION_GATE), failure, disp("ga", DEV, cause=CAUSE_ESCALATION_GATE)]
        self.assertEqual(event_links.gate_dispatch(mine, failure)["id"], "ga")

    def test_none_when_no_gate(self):
        failure = rep("rf", DEV, FAIL)
        self.assertIsNone(event_links.gate_dispatch([failure], failure))


class TestRanFor(unittest.TestCase):
    def test_a_check_before_the_report_that_answers_another_one_does_not_count(self):
        report = rep("tr", DEV, DONE)
        mine = [disp("a", DEV, answers="x", cause=CAUSE_TEST_RUN), report]
        self.assertFalse(event_links.ran_for(mine, mine, report, CAUSE_TEST_RUN))

    def test_report_logged_while_a_check_runs_is_checked_once(self):
        first, second = rep("d1", DEV, DONE), rep("d2", DEV, DONE)
        in_flight = [first, disp("c1", DEV, answers="d1", cause=CAUSE_TEST_RUN), second, rep("c1", DEV, DONE)]
        self.assertFalse(event_links.ran_for(in_flight, in_flight, second, CAUSE_TEST_RUN))  # c1 started before d2: one more check is due
        checked = [*in_flight, disp("c2", DEV, answers="c1", cause=CAUSE_TEST_RUN), rep("c2", DEV, DONE)]
        self.assertTrue(event_links.ran_for(checked, checked, second, CAUSE_TEST_RUN))

    def test_key_points_to_report(self):
        report = rep("tr", DEV, DONE)
        mine = [disp("a", DEV, answers="tr", cause=CAUSE_TEST_RUN), report]
        self.assertTrue(event_links.ran_for(mine, mine, report, CAUSE_TEST_RUN))

    def test_key_absent_counts_after_report(self):
        report = rep("tr", DEV, DONE)
        mine = [report, disp("a", DEV, cause=CAUSE_TEST_RUN)]
        self.assertTrue(event_links.ran_for(mine, mine, report, CAUSE_TEST_RUN))


class TestBatchCovered(unittest.TestCase):
    def setUp(self):
        self.evs = [rep("d1", DEV, DONE), rep("d2", DEV, DONE), disp("b", DEV, answers=["d1"])]

    def test_list_covers_by_id_not_position(self):
        self.evs[2][EVENT_ANSWERS_KEY] = ["d1"]
        self.assertTrue(event_links.batch_covered(self.evs, 2, 0))
        self.assertFalse(event_links.batch_covered(self.evs, 2, 1))

    def test_list_covers_report_after_batch(self):
        evs = [disp("b", DEV, answers=["d9"]), rep("d9", DEV, DONE)]
        self.assertTrue(event_links.batch_covered(evs, 0, 1))

    def test_no_list_uses_position(self):
        evs = [rep("d1", DEV, DONE), disp("b", DEV, answers="d1"), rep("d2", DEV, DONE)]
        self.assertTrue(event_links.batch_covered(evs, 1, 0))
        self.assertFalse(event_links.batch_covered(evs, 1, 2))

    def test_no_report_or_no_id_is_not_covered(self):
        self.assertFalse(event_links.batch_covered(self.evs, 2, -1))
        self.assertFalse(event_links.batch_covered([{"ev": EV_REPORT}, disp("b", DEV, answers=[])], 1, 0))


class TestDispatchLinks(unittest.TestCase):
    def test_latest_report_of_task_skipping_escalation_gate(self):
        evs = [
            rep("r1", DEV, DONE, task="t"),
            disp("gate", DEV, task="t", cause=CAUSE_ESCALATION_GATE),
            rep("gate", DEV, FAIL, task="t"),
        ]
        self.assertEqual(event_links.dispatch_links(evs, {"task": "t"}), {EVENT_ANSWERS_KEY: "r1"})

    def test_empty_when_no_report(self):
        self.assertEqual(event_links.dispatch_links([], {"task": "t"}), {EVENT_ANSWERS_KEY: ""})

    def test_batch_lists_last_dev_done_per_task(self):
        evs = [rep("a1", DEV, DONE, task="a"), rep("a2", DEV, DONE, task="a"), rep("b1", DEV, FAIL, task="b"), rep("c1", DEV, DONE, task="c")]
        self.assertEqual(event_links.dispatch_links(evs, {"task": "m", "tasks": ["a", "b", "c"]}), {EVENT_ANSWERS_KEY: ["a2", "c1"]})


class TestOrchWriter(PhaseHarness, unittest.TestCase):
    def test_reviewer_dispatch_answers_dev_report_id(self):
        dev = self.batch()[0]
        self.answer(dev, "VERDICT: DONE")
        self.batch_agents()
        with open(os.path.join(self.d, ".work", "s", ORCH_LOG), encoding="utf-8") as f:
            events = [json.loads(line) for line in f if line.strip()]
        k = max(i for i, e in enumerate(events) if e["ev"] == EV_DISPATCH and e.get("role") == REVIEWER)
        latest = [e for e in events[:k] if e["ev"] == EV_REPORT and e.get("task") == "task-1"][-1]
        self.assertEqual(events[k][EVENT_ANSWERS_KEY], latest["id"])
        self.assertIn(dev["id"], [e["id"] for e in events if e["ev"] == EV_REPORT])
