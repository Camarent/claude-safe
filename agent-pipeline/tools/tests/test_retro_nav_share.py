import contextlib
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import READ_ONLY_FLAG, SESS_LP_CALLS, SESS_SEARCH_CALLS
from retro import retro_numbers as rn
from retro.role_lines import ROLE_ORDER, _calls, role_lines
from tests.support.tmpdirs import tracked_mkdtemp


def row(kind, grep, nav, units=1000.0):
    return (kind, "", {"grep": grep, "nav": nav, "offload": 0, "units": units})


def role_line(lines, kind):
    return next(line for line in lines if f" {kind:<13} " in line)


class RoleLinesTest(unittest.TestCase):
    def test_every_role_prints_with_goal_flag_under_share(self):
        lines = role_lines({"s1": [row("dev", 9, 1), row("dev", 0, 0)]})
        self.assertIn("RETRO-ROLE s1 dev", lines[0])
        self.assertIn("sessions 2", lines[0])
        self.assertIn("search 10, lp 1, nav share 10% <30% goal", lines[0])
        for kind in ROLE_ORDER:
            self.assertTrue(any(f" {kind:<13} " in line for line in lines), kind)

    def test_share_at_goal_has_no_flag(self):
        line = role_line(role_lines({"s1": [row("dev", 3, 7)]}), "dev")
        self.assertIn("nav share 70%", line)
        self.assertNotIn("goal", line)

    def test_few_calls_no_flag(self):
        line = role_line(role_lines({"s1": [row("dev", 4, 0)]}), "dev")
        self.assertIn("nav share 0%", line)
        self.assertNotIn("goal", line)

    def test_no_search_calls_prints_na(self):
        line = role_line(role_lines({"s1": [row("lead", 0, 0)]}), "lead")
        self.assertIn("nav share n/a", line)

    def test_stage_without_transcripts_takes_dev_sessions_from_metrics(self):
        metrics = [
            {"ev": "session", "stage": "s3", "agent": "dev", "cost_usd": 0.25},
            {"ev": "session", "stage": "s3", "agent": "dev", "cost_usd": 0.75},
        ]
        line = role_line(role_lines({"s3": []}, {"s3": metrics}), "dev")
        self.assertIn("RETRO-ROLE s3 dev", line)
        self.assertIn("sessions 2, cost $1.00, search 0, lp 0, nav share n/a", line)
        self.assertTrue(line.endswith(", source metrics"), line)

    def test_non_numeric_metrics_cost_counts_as_zero(self):
        metrics = [
            {"ev": "session", "stage": "s4", "agent": "dev", "cost_usd": "n/a"},
            {"ev": "session", "stage": "s4", "agent": "dev", "cost_usd": 0.5},
        ]
        line = role_line(role_lines({"s4": []}, {"s4": metrics}), "dev")
        self.assertIn("sessions 2, cost $0.50, search 0, lp 0, nav share n/a", line)

    def test_transcript_role_ignores_metrics_sessions(self):
        metrics = {"s1": [{"ev": "session", "stage": "s1", "agent": "dev", "cost_usd": 9.0}]}
        line = role_line(role_lines({"s1": [row("dev", 3, 7)]}, metrics), "dev")
        self.assertIn("sessions 1, cost 1.0k units", line)
        self.assertNotIn("source metrics", line)

    def test_calls_prefers_session_keys(self):
        self.assertEqual(_calls({SESS_SEARCH_CALLS: 8, SESS_LP_CALLS: 3, "search": 1, "grep": 0, "nav": 0}), (8, 3))

    def test_calls_falls_back_to_search_key_then_grep_nav(self):
        self.assertEqual(_calls({"search": 5, "grep": 0, "nav": 2}), (5, 2))
        self.assertEqual(_calls({"grep": 4, "nav": 2}), (6, 2))

    def test_role_lines_golden_output(self):
        rows = {"s1": [row("dev", 9, 1, units=2000.0), row("lead", 0, 0, units=500.0)], "s2": [row("tester", 3, 7, units=1000.0)]}
        self.assertEqual(
            role_lines(rows),
            [
                "RETRO-ROLE s1 dev           sessions 1, cost 2.0k units, search 10, lp 1, nav share 10% <30% goal",
                "RETRO-ROLE s1 reviewer      sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s1 architect     sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s1 sec-auditor   sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s1 arch-auditor  sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s1 lead          sessions 1, cost 0.5k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 dev           sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 reviewer      sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 architect     sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 sec-auditor   sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 arch-auditor  sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 lead          sessions 0, cost 0.0k units, search 0, lp 0, nav share n/a",
                "RETRO-ROLE s2 tester        sessions 1, cost 1.0k units, search 10, lp 7, nav share 70%",
            ],
        )


def _turn(ts):
    u = {"input_tokens": 5, "cache_creation_input_tokens": 1_000_000, "cache_read_input_tokens": 0, "output_tokens": 10}
    return {"type": "assistant", "timestamp": ts, "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": u}}


def _lead_bash(cmd):
    return {"type": "assistant", "entrypoint": "cli", "message": {"id": "b", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}}


def _write_jsonl(path, recs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in recs) + "\n")


class ReadOnlyTest(unittest.TestCase):
    def setUp(self):
        d = tracked_mkdtemp()
        self.metrics = os.path.join(d, "metrics.jsonl")
        self.orch = os.path.join(d, "phases", "p1", "orch.jsonl")
        self.projects = os.path.join(d, "projects")
        _write_jsonl(self.orch, [{"ev": "start", "t": 1793872800.0}, {"ev": "start", "t": 1793880000.0}])  # 2026-11-05 10:00 and 12:00 UTC
        _write_jsonl(
            os.path.join(self.projects, "sid1.jsonl"), [_lead_bash("python3 -I wave.py run --stage s"), _turn("2026-11-05T11:00:00Z")]
        )  # an interactive lead, one turn inside the window
        _write_jsonl(self.metrics, [{"ev": "session", "stage": "s1"}])

    def run_main(self, *flags):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rn.main([*flags, "--orch", self.orch, "--metrics", self.metrics, self.projects])
        return buf.getvalue()

    def test_read_only_leaves_metrics_bytes_unchanged_and_plain_run_appends(self):
        with open(self.metrics, "rb") as f:
            before = f.read()
        out = self.run_main(READ_ONLY_FLAG)
        with open(self.metrics, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("RETRO-ROLE s1 dev", out)
        self.run_main()
        with open(self.metrics, "rb") as f:
            self.assertGreater(len(f.read()), len(before))


class SessionCountsTest(unittest.TestCase):
    def setUp(self):
        d = tracked_mkdtemp()
        self.metrics = os.path.join(d, "metrics.jsonl")
        self.projects = os.path.join(d, "projects")
        _write_jsonl(os.path.join(self.projects, "sid1.jsonl"), [_turn("2026-11-05T11:00:00Z")])  # a headless session: no Bash, grep 0 nav 0
        self.session = {"ev": "session", "sid": "sid1", "stage": "s2", SESS_SEARCH_CALLS: 12, SESS_LP_CALLS: 3}
        _write_jsonl(self.metrics, [self.session])

    def test_analyse_takes_stage_and_session_counts(self):
        rows = rn.analyse([self.projects], 0.0, {"sid1"}, {"sid1": self.session})[1]
        self.assertEqual(rows[0][2]["stage"], "s2")
        self.assertEqual(_calls(rows[0][2]), (12, 3))

    def test_main_labels_role_line_with_session_stage_and_counts(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rn.main([READ_ONLY_FLAG, "--metrics", self.metrics, self.projects])
        self.assertIn("RETRO-ROLE s2 lead", buf.getvalue())
        self.assertIn("search 12, lp 3, nav share 25%", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
