"""Which looks share an examiner session (exam_groups): the budget, the shared files, the order, and the look no session reached."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.configuration.exam_batches import EXAM_BUDGET_TOKENS, EXAM_PACK_MAX_CHARS
from pipeline.exam_groups import Load, expected_end, groups


def names(loads, **budget):
    return [[load.look for load in group] for group in groups(loads, **budget)]


def small(look, *files, **fields):
    return Load(look, 2000, frozenset(files), **fields)


class GroupTest(unittest.TestCase):
    def test_no_session_of_several_looks_is_expected_to_end_above_the_budget(self):
        loads = [Load(f"L{n}", n * 4000) for n in range(1, 13)]
        made = groups(loads)
        self.assertEqual(sorted(load.look for group in made for load in group), sorted(load.look for load in loads))
        for group in made:
            self.assertLessEqual(expected_end(group), EXAM_BUDGET_TOKENS)
        self.assertLess(len(made), len(loads))

    def test_a_look_that_is_too_big_for_the_budget_still_gets_a_session(self):
        self.assertEqual(names([Load("L1", 10**6), small("L2")]), [["L1"], ["L2"]])

    def test_two_full_packs_fit_one_session(self):
        self.assertEqual(len(groups([Load("L1", EXAM_PACK_MAX_CHARS), Load("L2", EXAM_PACK_MAX_CHARS)])), 1)

    def test_entries_that_share_files_go_together_first(self):
        loads = [small("L1", "a", "b"), small("L2", "x"), small("L3", "y"), small("L4", "a"), small("L5", "a", "b")]
        self.assertEqual(names(loads, budget=expected_end(loads[:3])), [["L1", "L5", "L4"], ["L2", "L3"]])

    def test_the_deep_entries_come_first(self):
        self.assertEqual(names([small("L1", deep=False), small("L2"), small("L3", deep=False), small("L4")]), [["L2", "L4", "L1"], ["L3"]])

    def test_what_an_earlier_session_did_not_reach_comes_first(self):
        self.assertEqual(names([small("L1"), small("L2", misses=1, deep=False)]), [["L2", "L1"]])

    def test_a_look_that_two_sessions_did_not_reach_runs_alone(self):
        self.assertEqual(names([small("L1"), small("L2", misses=2), small("L3")]), [["L2"], ["L1", "L3"]])

    def test_a_look_that_has_to_be_alone_joins_no_group_either(self):
        self.assertEqual(names([small("L1"), small("L2", misses=2), small("L3", misses=3), small("L4", misses=1)]), [["L3"], ["L2"], ["L4", "L1"]])

    def test_one_look_is_one_session_and_none_is_none(self):
        self.assertEqual((names([small("L1")]), names([])), ([["L1"]], []))


if __name__ == "__main__":
    unittest.main()
