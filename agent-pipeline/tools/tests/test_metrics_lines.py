"""pipeline/metrics.py: session, event and total lines in metrics.jsonl, and the per-model aggregate (synthetic data)."""

import argparse
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import metrics
from pipeline.claude import SUMS
from pipeline.configuration import EV_DISPATCH, EV_REPORT
from pipeline.ctx import Ctx
from pipeline.util import append_jsonl, read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp


def usage(cost=0.5, **extra):
    u = dict.fromkeys(SUMS, 1) | {"cost_usd": cost, "error": False, "sid": "sess-1"}
    return u | extra


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "s"))
        self.c = Ctx(argparse.Namespace(stage="s", dir=self.d))

    def lines(self):
        return read_jsonl(self.c.metrics)

    def test_session_line_keeps_sid_verdict_and_adds_cost(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(0.25), verdict="DONE", task="t1")
        self.assertEqual((rec["ev"], rec["agent"], rec["model"], rec["sid"], rec["verdict"], rec["task"]), ("session", "dev", "haiku", "sess-1", "DONE", "t1"))
        self.assertEqual(self.c.cost, 0.25)
        self.assertEqual(self.lines(), [rec])

    def test_session_row_has_no_wave_field(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        self.assertNotIn("wave", rec)
        self.assertEqual(self.lines(), [rec])

    def test_reason_is_stored_only_for_blocked_and_fail(self):
        blocked = metrics.session_line(self.c, "a1", "dev", "haiku", usage(), verdict="BLOCKED", reason="tests/x.js missing")
        fail = metrics.session_line(self.c, "a2", "reviewer", "haiku", usage(), verdict="FAIL", reason="no test")
        done = metrics.session_line(self.c, "a3", "dev", "haiku", usage(), verdict="DONE", reason="all green")
        empty = metrics.session_line(self.c, "a4", "dev", "haiku", usage(), verdict="BLOCKED")
        self.assertEqual((blocked["reason"], fail["reason"]), ("tests/x.js missing", "no test"))
        self.assertNotIn("reason", done)
        self.assertNotIn("reason", empty)

    def test_no_model_records_the_agent_default_and_scripts_stay_null(self):
        from unittest import mock

        with mock.patch("pipeline.requests.agent_types", return_value={"sec-auditor": {"model": "opus"}}):
            self.assertEqual(metrics.session_line(self.c, "a1", "sec-auditor", None, usage())["model"], "opus")
            self.assertEqual(metrics.session_line(self.c, "a2", "sec-auditor", "sonnet", usage())["model"], "sonnet")
            self.assertIsNone(metrics.session_line(self.c, "a3", "script", None, usage())["model"])

    def test_tools_and_search_are_stored_only_when_present(self):
        plain = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        rich = metrics.session_line(self.c, "a2", "dev", "haiku", usage(tools={"Grep": 3}, search={"grep": 3}))
        self.assertNotIn("tools", plain)
        self.assertNotIn("search", plain)
        self.assertEqual((rich["tools"], rich["search"]), ({"Grep": 3}, {"grep": 3}))

    def test_seconds_api_is_stored_only_when_present(self):
        plain = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        rich = metrics.session_line(self.c, "a2", "dev", "haiku", usage(seconds_api=4.5))
        self.assertNotIn("seconds_api", plain)
        self.assertEqual(rich["seconds_api"], 4.5)

    def test_event_line_is_free_form_and_not_a_session(self):
        metrics.event(self.c, "context", files=7, skipped=False)
        (line,) = self.lines()
        self.assertEqual((line["ev"], line["stage"], line["files"], line["skipped"]), ("context", "s", 7, False))
        self.assertEqual(metrics.aggregate(self.lines()), {})

    def test_total_line_counts_every_session_and_has_no_waves(self):
        metrics.session_line(self.c, "a1", "dev", "haiku", usage(0.5))
        metrics.session_line(self.c, "a2", "dev", "haiku", usage(0.5))
        metrics.total_line(self.c)
        total = self.lines()[-1]
        self.assertEqual((total["ev"], total["sessions"], total["cost_usd"]), ("total", 2, 1.0))
        self.assertNotIn("waves", total)
        self.assertNotIn("wave", total)

    def test_total_line_gets_the_busy_report_wall_and_average(self):
        # two steps: 10-20 and 15-30 -> wall 20 s, busy 10 + 15 = 25 s, average 1.25
        append_jsonl(self.c.log, {"ev": EV_DISPATCH, "id": "d1", "t": 10.0})
        append_jsonl(self.c.log, {"ev": EV_DISPATCH, "id": "d2", "t": 15.0})
        append_jsonl(self.c.log, {"ev": EV_REPORT, "id": "d1", "t": 20.0})
        append_jsonl(self.c.log, {"ev": EV_REPORT, "id": "d2", "t": 30.0})
        metrics.total_line(self.c)
        total = self.lines()[-1]
        self.assertEqual((total["seconds_wall"], total["busy_average"]), (20.0, 1.25))

    def test_total_line_without_steps_gives_zero_wall_and_average(self):
        metrics.total_line(self.c)
        total = self.lines()[-1]
        self.assertEqual((total["seconds_wall"], total["busy_average"]), (0.0, 0.0))

    def test_old_wave_rows_and_wave_fields_are_read_and_ignored(self):
        # a mixed metrics.jsonl: old rows with a wave field on sessions, ev "wave" and "waves" on the total, next to new rows
        def session(sid, cost, **extra):
            return {
                "ev": "session",
                "ts": "t",
                "stage": "s",
                "id": sid,
                "task": "",
                "agent": "dev",
                "model": "haiku",
                "provider": "claude",
                "verdict": "DONE",
                "error": False,
                "sid": "x",
                **dict.fromkeys(SUMS, 1),
                "cost_usd": cost,
            } | extra

        append_jsonl(self.c.metrics, session("a1", 0.5, wave=1))
        append_jsonl(self.c.metrics, {"ev": "wave", "ts": "t", "stage": "s", "wave": 1, "sessions": 1, "cost_usd": 0.5})
        append_jsonl(self.c.metrics, {"ev": "total", "ts": "t", "stage": "s", "waves": 1, "sessions": 1, "cost_usd": 0.5})
        append_jsonl(self.c.metrics, session("a2", 0.25))
        agg = metrics.aggregate(self.lines())
        self.assertEqual((agg[("haiku", "dev")]["sessions"], agg[("haiku", "dev")]["cost_usd"]), (2, 0.75))
        events = [{"ev": EV_DISPATCH, "id": "a1", "role": "dev"}, {"ev": EV_DISPATCH, "id": "a2", "role": "dev"}]
        self.assertEqual(metrics.missing_sessions(events, self.lines()), [])
        metrics.total_line(self.c)
        total = self.lines()[-1]
        self.assertEqual((total["sessions"], total["cost_usd"]), (2, 0.75))

    def test_aggregate_groups_by_model_and_agent(self):
        metrics.session_line(self.c, "a1", "dev", "haiku", usage(0.5))
        metrics.session_line(self.c, "a2", "dev", "haiku", usage(0.25))
        metrics.session_line(self.c, "a3", "dev", "sonnet", usage(1.0))
        agg = metrics.aggregate(self.lines())
        self.assertEqual(set(agg), {("haiku", "dev"), ("sonnet", "dev")})
        self.assertEqual((agg[("haiku", "dev")]["sessions"], agg[("haiku", "dev")]["cost_usd"]), (2, 0.75))


if __name__ == "__main__":
    unittest.main()
