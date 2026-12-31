"""Nit tier: a nit-only reviewer FAIL closes as PASS only after NIT_TIER_ROUNDS failed rounds; its nits are not filed into the backlog file (the nits store keeps them, see test_nits_store); a real finding is never closed."""

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps_review
from pipeline.configuration import BACKLOG_NOTES_PATH, EV_REPORT, FAIL, MAX_ROUNDS, PASS
from tests.support.tmpdirs import tracked_mkdtemp

NITS = "wrong 0, risky 0, nit 2\n- rename the helper foo\n- drop the unused import bar\n"
REAL = "wrong 1, risky 0, nit 1\n- pipeline/x.py:12 returns the wrong value\n- rename the helper foo\n"


class NitTierTest(unittest.TestCase):
    def setUp(self):
        self.dir = tracked_mkdtemp()
        self.a = types.SimpleNamespace(dir=self.dir, stage="s")
        self.task = {"id": "nit-task"}
        self.last = {"id": "r9", "ev": EV_REPORT, "role": "reviewer", "verdict": FAIL, "file": os.path.join(self.dir, "review.md")}
        self.backlog = os.path.join(self.dir, BACKLOG_NOTES_PATH)
        self.log = mock.Mock()
        self.disp = mock.Mock(return_value={"action": "dispatch", "role": "dev"})

    def _run(self, rounds, text, extra_rounds=0):
        with open(self.last["file"], "w", encoding="utf-8") as f:
            f.write(text)
        return steps_review.after_reviewer(
            self.a,
            self.task,
            [self.last],
            "r9",
            types.SimpleNamespace(rounds=rounds),
            self.last,
            steps_review.ReviewerDeps(self.disp, extra_rounds, self.log),
        )

    def test_nit_only_fail_before_n_is_not_closed(self):
        with mock.patch.object(steps_review, "NIT_TIER_ROUNDS", 3):
            out = self._run(1, NITS)  # one failed round: the dev reworks the nits
        self.assertEqual(out, {"action": "dispatch", "role": "dev"})
        self.assertEqual(self.disp.call_count, 1)
        self.log.assert_not_called()
        self.assertFalse(os.path.exists(self.backlog))

    def test_nit_only_fail_at_configured_n_closes_as_pass_without_backlog_entries(self):
        # the default N is MAX_ROUNDS: a fixed round count, so a huge N in limits.py fails this test
        self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        self.disp.assert_not_called()
        self.log.assert_called_once()
        self.assertEqual(self.log.call_args.args[1]["verdict"], PASS)
        self.assertFalse(os.path.exists(self.backlog))

    def test_nit_only_fail_with_work_left_at_the_turn_cap_is_never_closed(self):
        self.last |= {"unchecked": ["the lock path"], "unfinished": True}
        self.assertIsNotNone(self._run(MAX_ROUNDS, NITS))
        self.log.assert_not_called()

    def test_nit_only_fail_with_a_list_for_information_closes_as_pass(self):
        self.last["unchecked"] = ["the lock path"]
        self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        self.assertEqual(self.log.call_args.args[1]["verdict"], PASS)

    def test_real_finding_is_never_closed(self):
        out = self._run(MAX_ROUNDS, REAL)
        self.assertIsNotNone(out)  # the lead is asked, or an extra round runs: never a PASS
        self.log.assert_not_called()
        self.assertFalse(os.path.exists(self.backlog))


if __name__ == "__main__":
    unittest.main()
