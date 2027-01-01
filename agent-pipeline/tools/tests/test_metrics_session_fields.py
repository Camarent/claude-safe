"""metrics._add_optional: turn cap, cap_hit, lp and search call counts on session rows; claude.max_turns_of reads the cap."""

import argparse
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, metrics, session_totals
from pipeline.claude import SUMS
from pipeline.configuration import SESS_CAP_HIT, SESS_LP_CALLS, SESS_SEARCH_CALLS, SESS_TURN_CAP
from pipeline.ctx import Ctx
from pipeline.turn_caps import warn_turn
from tests.support.tmpdirs import tracked_mkdtemp


def usage(**extra):
    u = dict.fromkeys(SUMS, 1) | {"cost_usd": 0.5, "error": False, "sid": "sess-1"}
    return u | extra


def write_transcript(projects, answers):
    """Write the transcript of session sess-1 under the PROJECTS folder: ANSWERS model answers, one message id each, no tool calls."""
    folder = os.path.join(projects, "proj")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "sess-1.jsonl"), "w", encoding="utf-8") as fh:
        for i in range(answers):
            fh.write(json.dumps({"type": "assistant", "message": {"id": f"m{i}", "content": []}}) + "\n")


class SessionFieldsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "s"))
        self.c = Ctx(argparse.Namespace(stage="s", dir=self.d))
        self.projects = os.path.join(self.d, "projects")
        os.makedirs(self.projects)
        patcher = mock.patch.object(session_totals, "CLAUDE_PROJECTS_DIR", self.projects)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cap_hit_false_when_answers_stay_within_warning_though_turns_pass_cap(self):
        write_transcript(self.projects, warn_turn(20))
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=50, turn_cap=20))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (20, False))

    def test_cap_hit_false_when_answers_pass_warning_but_stay_under_cap(self):
        write_transcript(self.projects, warn_turn(20) + 1)
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=5, turn_cap=20))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (20, False))

    def test_cap_hit_true_when_answers_reach_cap(self):
        write_transcript(self.projects, 20)
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=5, turn_cap=20))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (20, True))

    def test_cap_hit_false_when_answers_are_35_of_cap_39_though_turns_are_37(self):
        write_transcript(self.projects, 35)
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=37, turn_cap=39))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (39, False))

    def test_cap_hit_false_when_capped_session_has_no_transcript(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=5, turn_cap=40, sid=""))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (40, False))

    def test_cap_hit_false_when_capped_session_has_a_sid_but_no_transcript_file(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=5, turn_cap=40, sid="sess-missing"))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (40, False))

    def test_cap_hit_true_when_claude_reports_it_though_answers_stay_below_warning(self):
        write_transcript(self.projects, warn_turn(20))
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turn_cap=20, cap_hit=True))
        self.assertIs(rec[SESS_CAP_HIT], True)

    def test_no_turn_cap_and_no_reported_cap_hit_gives_neither_field(self):
        write_transcript(self.projects, 50)
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=50))
        self.assertNotIn(SESS_TURN_CAP, rec)
        self.assertNotIn(SESS_CAP_HIT, rec)

    def test_no_cap_gives_no_cap_fields(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=20))
        self.assertNotIn(SESS_TURN_CAP, rec)
        self.assertNotIn(SESS_CAP_HIT, rec)

    def test_old_usage_dict_gives_unchanged_row(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        self.assertEqual(set(rec), {"ev", "ts", "stage", "id", "task", "agent", "model", "provider", *SUMS, "sid", "verdict", "error"})

    def test_lp_and_search_calls_are_counted_from_search(self):
        search = {"local:find": 2, "local:nav-def": 1, "grep": 4, "glob": 3}
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(search=search))
        self.assertEqual((rec[SESS_LP_CALLS], rec[SESS_SEARCH_CALLS]), (3, 4))

    def test_empty_search_gives_no_call_fields(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(search={}))
        self.assertNotIn(SESS_LP_CALLS, rec)
        self.assertNotIn(SESS_SEARCH_CALLS, rec)

    def test_max_turns_of_reads_the_flag_or_is_zero(self):
        self.assertEqual(claude.max_turns_of(["-p", "--max-turns", "20", "--output-format"]), 20)
        self.assertEqual(claude.max_turns_of(["-p", "--output-format", "json"]), 0)

    def test_usage_carries_the_turn_cap(self):
        self.assertEqual(claude.usage({}, turn_cap=20)["turn_cap"], 20)
        self.assertEqual(claude.usage({})["turn_cap"], 0)


if __name__ == "__main__":
    unittest.main()
