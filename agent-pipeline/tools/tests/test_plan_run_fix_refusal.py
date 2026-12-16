"""plan_run.check_now: a fix_stage refusal (PlanError from rewave) becomes a problem line instead of aborting the check."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_run
from pipeline.plan_phases import PlanError
from tests.support.tmpdirs import tracked_mkdtemp

REFUSAL = "rewave: cannot move task-1 to wave 1: it shares a Predicted path with task-2"


class CheckNowFixRefusalTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.sd_ok = os.path.join(self.d, "stage-ok")
        self.sd_bad = os.path.join(self.d, "stage-bad")
        for sd in (self.sd_ok, self.sd_bad):
            os.makedirs(sd)

    def _run(self, fix_side_effect):
        """check_now on two stage folders; fix_stage is patched, the check of the stage is patched to a clean result."""
        with (
            mock.patch.object(plan_run, "feature_dir", return_value=self.d),
            mock.patch.object(plan_run, "stage_dirs", return_value=[self.sd_bad, self.sd_ok]),
            mock.patch.object(plan_run, "repo_of", return_value=self.d),
            mock.patch.object(plan_run, "ensure_publish", return_value=False),
            mock.patch.object(plan_run, "publish_problems", return_value=[]),
            mock.patch.object(plan_run, "check_stage", return_value=(0, [])),
            mock.patch.object(plan_run, "fix_stage", side_effect=fix_side_effect) as fix,
        ):
            n, probs = plan_run.check_now(mock.Mock(), "")
        return n, probs, fix

    def test_refusal_is_a_problem_and_other_stages_still_fixed(self):
        """A refusal on one stage returns n>0 with the refusal text; the next stage is still fixed."""
        n, probs, fix = self._run([PlanError(REFUSAL), []])
        self.assertGreater(n, 0)
        self.assertIn(REFUSAL, probs)
        self.assertEqual(fix.call_count, 2)

    def test_no_refusal_returns_check_problems_only(self):
        """Decoy: with no refusal the result is the check result unchanged."""
        n, probs, fix = self._run([[], []])
        self.assertEqual(n, 0)
        self.assertEqual(probs, [])
        self.assertEqual(fix.call_count, 2)


if __name__ == "__main__":
    unittest.main()
