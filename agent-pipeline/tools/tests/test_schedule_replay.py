"""Schedule replay: the real slot loop on a virtual clock gives the slot-rule and round-rule figures of a recorded stage (synthetic logs and a hand-computed graph)."""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support import schedule_replay
from tests.support.tmpdirs import tracked_mkdtemp


def _synthetic_steps():
    # x: task X, 4 s. y: task Y, 1 s. z: task Y, 1 s, waits for y.
    return [
        {"id": "x", "task": "X", "seconds": 4.0},
        {"id": "y", "task": "Y", "seconds": 1.0},
        {"id": "z", "task": "Y", "seconds": 1.0},
    ]


def _chain_steps():
    # x: task X, 2 s. y: task Y, 1 s. z: task Y, 3 s, waits for y (chain edge). 3 slots.
    return [
        {"id": "x", "task": "X", "seconds": 2.0},
        {"id": "y", "task": "Y", "seconds": 1.0},
        {"id": "z", "task": "Y", "seconds": 3.0},
    ]


class ReplayFiguresTest(unittest.TestCase):
    def test_slot_rule_frees_the_slot_of_y_for_z(self):  # C2
        # 2 slots. Slot rule: x and y start at 0; y ends at 1, z starts at 1 and ends at 2; x ends at 4.
        # Wall 4 s; busy 4 + 1 + 1 = 6 s; busy average 6 / 4 = 1.5.
        wall, busy = schedule_replay.replay(_synthetic_steps(), 2, round_rule=False)
        self.assertAlmostEqual(wall, 4.0)
        self.assertAlmostEqual(busy, 1.5)

    def test_chain_edge_delays_z_until_y_ends(self):  # C2, the chain rule
        # 3 slots. With the chain edge: x and y start at 0; y ends at 1, z starts at 1 and ends at 4; x ends at 2.
        # Wall 4 s; busy 2 + 1 + 3 = 6 s; busy average 6 / 4 = 1.5.
        wall, busy = schedule_replay.replay(_chain_steps(), 3, round_rule=False)
        self.assertAlmostEqual(wall, 4.0)
        self.assertAlmostEqual(busy, 1.5)

    def test_without_chain_edge_z_starts_at_zero(self):  # C2, the chain rule removed
        # Without the chain edge z is ready at 0 with 3 slots: x, y and z start at 0; z ends at 3.
        # Wall 3 s; busy 6 s; busy average 6 / 3 = 2.0.
        steps = _chain_steps()
        with mock.patch.object(schedule_replay, "chain_deps", return_value={s["id"]: None for s in steps}):
            wall, busy = schedule_replay.replay(steps, 3, round_rule=False)
        self.assertAlmostEqual(wall, 3.0)
        self.assertAlmostEqual(busy, 2.0)

    def test_round_rule_waits_for_x_before_z_starts(self):  # C2
        # Round rule: x and y start at 0 and the set waits for x (end 4); z starts at 4 and ends at 5.
        # Wall 5 s; busy 6 s; busy average 6 / 5 = 1.2.
        wall, busy = schedule_replay.replay(_synthetic_steps(), 2, round_rule=True)
        self.assertAlmostEqual(wall, 5.0)
        self.assertAlmostEqual(busy, 1.2)

    def test_slot_rule_wall_is_not_longer_than_round_rule_wall_on_the_same_input(self):  # C1
        slot = schedule_replay.replay(_synthetic_steps(), 2, round_rule=False)
        rnd = schedule_replay.replay(_synthetic_steps(), 2, round_rule=True)
        self.assertLessEqual(slot[0], rnd[0])
        self.assertGreater(slot[1], rnd[1])

    def test_empty_log_gives_zero_figures(self):
        self.assertEqual(schedule_replay.replay([], 2, round_rule=False), (0.0, 0.0))


class RecordedLogTest(unittest.TestCase):
    def _log(self, lines):
        d = tracked_mkdtemp()
        path = os.path.join(d, "orch.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for e in lines:
                f.write(json.dumps(e) + "\n")
        return path

    def test_fixture_copies_only_id_task_and_seconds(self):  # C3
        path = self._log(
            [
                {"ev": "dispatch", "id": "a1", "task": "t1", "role": "dev", "prompt": "SECRET", "t": 100},
                {"ev": "report", "id": "a1", "task": "t1", "verdict": "DONE", "why": "SECRET", "t": 130},
                {"ev": "dispatch", "id": "a2", "task": "t2", "t": 110},  # no report: left out
                {"ev": "report", "id": "a3", "task": "t3", "t": 140},  # no dispatch: left out
            ]
        )
        steps = schedule_replay.steps_from_log(path)
        self.assertEqual(steps, [{"id": "a1", "task": "t1", "seconds": 30}])

    def test_no_path_prints_usage_and_returns_1(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = schedule_replay.main(["replay"])
        self.assertEqual(code, 1)
        self.assertIn("usage:", out.getvalue())

    def test_missing_log_is_reported_not_recoverable(self):  # C3
        d = tracked_mkdtemp()
        missing = os.path.join(d, "orch.jsonl")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = schedule_replay.main(["replay", missing])
        self.assertEqual(code, 1)
        self.assertIn("not recoverable: no event log at", out.getvalue())
