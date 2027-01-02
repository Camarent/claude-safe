"""pr-ready fix rounds: a FAIL on new PR alerts gets one fix-plan-pr-<n> step and pr-ready-<n+1>; the round after the last allowed one carries --final."""

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import phases
from pipeline.configuration import DONE, EV_REPORT, FAIL
from pipeline.configuration.project import FINDINGS_FIX_ROUNDS_KEY


def _report(sid, verdict):
    return {"task": sid, "ev": EV_REPORT, "verdict": verdict, "file": f"{sid}.md"}


def _final(rounds, evs):
    """A _Final without its file reads: only the fields the pr-ready builder uses."""
    c = phases._Final.__new__(phases._Final)
    c.a = types.SimpleNamespace(dir=os.path.join(os.sep, "work"), stage="stage-x")
    c.name = "stage-x"
    c.cfg = {FINDINGS_FIX_ROUNDS_KEY: rounds}
    c.evs = evs
    c.rel_on = False
    c.last_phase = True
    return c


def _ids_and_prompts(c):
    """Every step the pr-ready builder yields for the current history, in order."""
    with (
        mock.patch.object(phases.pr_mode, "pr_active", return_value=True),
        mock.patch.object(phases, "check_fix_step", side_effect=lambda *args: {"id": args[2], "prompt": ""}),
    ):
        return [(s["id"], s["prompt"]) for group in phases._bump_and_ready(c) for s in group]


class PrFindingsRoundsTest(unittest.TestCase):
    def test_one_alert_gives_one_fix_round_then_the_graph_ends(self):
        evs = [_report("pr-ready", FAIL), _report("pr-ready-2", DONE)]
        steps = _ids_and_prompts(_final(2, evs))
        self.assertEqual([sid for sid, _ in steps], ["pr-ready", "fix-plan-pr-1", "pr-ready-2"])
        self.assertIn("--round 2", steps[2][1])
        self.assertNotIn("--final", steps[2][1])

    def test_a_stage_that_landed_gets_no_fix_round(self):
        with mock.patch.object(phases, "no_fix_round", return_value=True) as asked:
            steps = _ids_and_prompts(_final(2, [_report("pr-ready", FAIL)]))
        self.assertEqual([sid for sid, _ in steps], ["pr-ready"])
        self.assertEqual(asked.call_args.args[2], "fix-plan-pr-1")

    def test_first_ready_carries_round_one(self):
        steps = _ids_and_prompts(_final(2, []))
        self.assertEqual([sid for sid, _ in steps], ["pr-ready"])
        self.assertIn("ready", steps[0][1])
        self.assertIn("--round 1", steps[0][1])
        self.assertNotIn("--final", steps[0][1])

    def test_rounds_used_up_puts_final_on_the_last_ready(self):
        evs = [_report("pr-ready", FAIL), _report("pr-ready-2", FAIL), _report("pr-ready-3", FAIL)]
        steps = _ids_and_prompts(_final(2, evs))
        self.assertEqual([sid for sid, _ in steps], ["pr-ready", "fix-plan-pr-1", "pr-ready-2", "fix-plan-pr-2", "pr-ready-3"])
        self.assertIn("--round 3 --final", steps[4][1])
        self.assertNotIn("--final", steps[2][1])

    def test_zero_rounds_gives_final_at_once(self):
        steps = _ids_and_prompts(_final(0, []))
        self.assertEqual([sid for sid, _ in steps], ["pr-ready"])
        self.assertIn("--round 1 --final", steps[0][1])

    def test_pr_ready_fail_without_a_brief_round_left_is_not_retried(self):
        evs = [_report("pr-ready", FAIL)]
        steps = _ids_and_prompts(_final(0, evs))
        self.assertEqual([sid for sid, _ in steps], ["pr-ready"])

    def test_only_a_round_with_a_fix_round_left_accepts_fail(self):
        c = _final(1, [_report("pr-ready", FAIL), _report("pr-ready-2", FAIL)])
        with (
            mock.patch.object(phases.pr_mode, "pr_active", return_value=True),
            mock.patch.object(phases, "check_fix_step", side_effect=lambda *args: {"id": args[2], "ok": {DONE}}),
        ):
            oks = {s["id"]: s["ok"] for group in phases._bump_and_ready(c) for s in group}
        self.assertEqual(oks, {"pr-ready": {DONE, FAIL}, "fix-plan-pr-1": {DONE}, "pr-ready-2": {DONE}})


if __name__ == "__main__":
    unittest.main()
