"""metrics._add_optional: turn cap, cap_hit, lp and search call counts on session rows; claude.max_turns_of reads the cap."""

import argparse
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, metrics
from pipeline.claude import SUMS
from pipeline.configuration import SESS_CAP_HIT, SESS_LP_CALLS, SESS_SEARCH_CALLS, SESS_TURN_CAP
from pipeline.ctx import Ctx
from tests.support.tmpdirs import tracked_mkdtemp


def usage(**extra):
    u = dict.fromkeys(SUMS, 1) | {"cost_usd": 0.5, "error": False, "sid": "sess-1"}
    return u | extra


class SessionFieldsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "s"))
        self.c = Ctx(argparse.Namespace(stage="s", dir=self.d))

    def test_cap_hit_true_when_turns_reach_cap(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=20, turn_cap=20))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (20, True))

    def test_cap_hit_false_below_cap(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=5, turn_cap=20))
        self.assertEqual((rec[SESS_TURN_CAP], rec[SESS_CAP_HIT]), (20, False))

    def test_no_cap_gives_no_cap_fields(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage(turns=20))
        self.assertNotIn(SESS_TURN_CAP, rec)
        self.assertNotIn(SESS_CAP_HIT, rec)

    def test_old_usage_dict_gives_unchanged_row(self):
        rec = metrics.session_line(self.c, "a1", "dev", "haiku", usage())
        self.assertEqual(set(rec), {"ev", "ts", "stage", "wave", "id", "task", "agent", "model", "provider", *SUMS, "sid", "verdict", "error"})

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
