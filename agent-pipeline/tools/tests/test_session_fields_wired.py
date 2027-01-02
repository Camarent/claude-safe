"""The session fields reach metrics.jsonl: turn cap and cap hit (claude.usage, session), failed vibe cost (routed_session), escalation reason and task type (steps, metrics._add_optional). Synthetic data, no claude run."""

import argparse
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, metrics, providers, routed_session, steps_fields
from pipeline import session as session_mod
from pipeline.claude import SUMS
from pipeline.ctx import Ctx
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

ARGS = ["-p", "--model", "haiku", "--max-turns", "40", "--", "PROMPT"]
CLAUDE_ROW = {"role": "dev", "tier": 2, "provider": "claude", "model": "", "effort": "", "max_turns": None, "budget": None, "timeout": None}
VIBE_ROW = {"role": "dev", "tier": 2, "provider": "vibe", "model": "mistral-large", "effort": "medium", "max_turns": 40, "budget": 0.5, "timeout": 900}
CLAIMED_CLAUDE = {"provider": "claude", "model": "haiku", "stopped": "", "fallback": None}
FAILED_VIBE = {"provider": "vibe", "model": "mistral-large", "clean_failure": True, "error": "vibe config", "stopped": "", "cost_usd": 0.25}


def usage(cost=0.5, **extra):
    u = dict.fromkeys(SUMS, 1) | {"cost_usd": cost, "error": False, "sid": "sess-1"}
    return u | extra


class ClaudeUsageFields(unittest.TestCase):
    def test_max_turns_subtype_sets_cap_hit_and_turn_cap(self):
        out = claude.usage({"subtype": claude.MAX_TURNS_SUBTYPE, "is_error": True}, turn_cap=40)
        self.assertIs(out["cap_hit"], True)
        self.assertEqual(out["turn_cap"], 40)

    def test_other_result_has_no_cap_hit(self):
        out = claude.usage({"subtype": "success"})
        self.assertNotIn("cap_hit", out)

    def test_turn_cap_reads_max_turns_of_args(self):
        self.assertEqual(claude.max_turns_of(ARGS), 40)
        self.assertEqual(claude.max_turns_of(["-p", "--model", "haiku"]), 0)


class FailedVibeCost(unittest.TestCase):
    def setUp(self):
        self.claude_path = mock.patch.object(session_mod, "session", return_value=CLAIMED_CLAUDE)
        self.vibe_path = mock.patch.object(routed_session, "_vibe_run", return_value=FAILED_VIBE)
        self.mock_claude = self.claude_path.start()
        self.addCleanup(self.claude_path.stop)
        self.vibe_path.start()
        self.addCleanup(self.vibe_path.stop)
        route = mock.patch.object(providers, "route", return_value=VIBE_ROW)
        route.start()
        self.addCleanup(route.stop)

    def test_the_claude_rerun_row_carries_the_failed_vibe_cost(self):
        res = routed_session.session(ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res["fallback"], "vibe-failed")
        self.assertEqual((res["vibe_failed_cost"], res["failed_model"]), (0.25, "mistral-large"))
        self.mock_claude.assert_called_once()


class SessionRowFields(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "s"))
        self.c = Ctx(argparse.Namespace(stage="s", dir=self.d))

    def row(self, **extra):
        metrics.session_line(self.c, "a1", "dev", "haiku", usage(**extra))
        return read_jsonl(self.c.metrics)[-1]

    def test_fields_are_written_under_the_configured_names(self):
        rec = self.row(turn_cap=40, cap_hit=True, vibe_failed_cost=0.25, escalate_reason="missing: X", task_type="code")
        self.assertEqual(rec["turn_cap"], 40)
        self.assertIs(rec["cap_hit"], True)
        self.assertEqual(rec["fallback_cost"], 0.25)
        self.assertEqual(rec["escalation_reason"], "missing: X")
        self.assertEqual(rec["task_type"], "code")

    def test_a_lost_run_of_the_other_provider_has_a_row_and_its_cost_is_in_the_sum(self):
        """Sessions a90 and a149 of the batch of 2027-01-01: two plans ended at the turn cap of the other provider, 0.69 USD that no sum held."""
        lost = {
            "failed_provider": "vibe",
            "failed_model": "mistral-large",
            "vibe_failed_cost": 0.357,
            "vibe_failed_turns": 45,
            "vibe_failure_seconds": 90,
            "vibe_failure_error": "cap",
        }
        kept = self.row(cost=0.3, **lost)
        first = read_jsonl(self.c.metrics)[0]
        self.assertEqual(
            (first["provider"], first["model"], first["cost_usd"], first["seconds"], first["error"]), ("vibe", "mistral-large", 0.357, 90.0, "cap")
        )
        self.assertEqual((first["lost"], first["turns"]), (True, 45))
        self.assertEqual((kept["cost_usd"], kept["id"], "lost" in kept), (0.3, first["id"], False))  # the newest row of the id is the run that did the work
        self.assertAlmostEqual(self.c.cost, 0.657)

    def test_old_call_sites_write_no_new_keys(self):
        rec = self.row()
        for key in ("turn_cap", "cap_hit", "fallback_cost", "escalation_reason", "task_type"):
            self.assertNotIn(key, rec)


class ReportAndTaskFields(unittest.TestCase):
    def test_escalate_reason_is_the_text_after_the_colon(self):
        text = "VERDICT: ESCALATE\nESCALATE: PLAN GAP: missing: route /x\nmore detail"
        self.assertEqual(steps_fields.escalate_reason(text), "PLAN GAP: missing: route /x")

    def test_escalate_reason_takes_the_next_line_when_the_colon_line_is_empty(self):
        self.assertEqual(steps_fields.escalate_reason("VERDICT: ESCALATE\n\nthe reason\nrest"), "the reason")

    def test_no_escalate_line_gives_no_reason(self):
        self.assertEqual(steps_fields.escalate_reason("VERDICT: DONE\nall good"), "")

    def test_task_type_is_the_type_header_or_empty(self):
        d = tracked_mkdtemp()
        sd = os.path.join(d, ".work", "s")
        os.makedirs(sd)
        with open(os.path.join(sd, "t1.md"), "w", encoding="utf-8") as fh:
            fh.write("# t1\nType: report\n")
        with open(os.path.join(sd, "t2.md"), "w", encoding="utf-8") as fh:
            fh.write("# t2\nno header\n")
        self.assertEqual(steps_fields.task_type_field(d, "s", "t1"), "report")
        self.assertEqual(steps_fields.task_type_field(d, "s", "t2"), "")
        self.assertEqual(steps_fields.task_type_field(d, "s", "missing"), "")


if __name__ == "__main__":
    unittest.main()
