"""taskgates.base_tier_lines: the tiers the task gates skip (`gates_merge`, `gates_final`) run once per stage on the stage base; a red one is named, never cleared."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import taskgates
from tests.support.tmpdirs import tracked_mkdtemp

TIER = "stub-tier"
TIER2 = "stub-tier2"
STAGE = "s"


class BaseTierStampTest(unittest.TestCase):
    """taskgates.base_tier_lines: a base command that times out or cannot run (WARN_BAD_RC) is not checked, so the stamp is not written and the next gate run compares again. The stamp is written once every command finished, in the same format as before."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.root = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", STAGE))
        self.stamp = os.path.join(self.d, ".work", STAGE, taskgates.BASE_TIERS_STAMP)
        self.cfg = {"gates_final": [{"name": "tier", "cmd": TIER}, {"name": "tier2", "cmd": TIER2}]}
        self.calls = []

    def runner(self, rcs):
        def run(args, **kw):
            self.calls.append(args[-1])
            rc = rcs.get(args[-1], 0)
            return subprocess.CompletedProcess(args, rc, "", "")

        return run

    def lines(self, rcs):
        return taskgates.base_tier_lines(self.cfg, self.d, STAGE, self.root, [], {}, runner=self.runner(rcs))

    def test_timed_out_base_tier_is_not_stamped_and_is_named_not_checked(self):
        lines = self.lines({TIER: 124, TIER2: 0})
        self.assertFalse(os.path.exists(self.stamp))  # no stamp: the next gate run compares again
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("gate tier: not checked on the stage base", lines[0])
        self.assertIn("not green", lines[0])
        self.assertNotIn("red on the stage base", lines[0])
        self.lines({TIER: 124, TIER2: 0})
        self.assertEqual(self.calls.count(TIER), 2)  # compared again on the second call

    def test_cannot_run_base_tier_is_not_stamped(self):
        lines = self.lines({TIER2: 127})
        self.assertFalse(os.path.exists(self.stamp))
        self.assertEqual([x.split(": ")[-1] for x in lines], [TIER2])
        self.assertIn("not checked on the stage base", lines[0])

    def test_all_finished_writes_stamp_once_in_same_format(self):
        lines = self.lines({TIER: 1, TIER2: 0})
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("red on the stage base too", lines[0])
        with open(self.stamp, encoding="utf-8") as f:
            self.assertEqual(f.read(), json.dumps([TIER]) + "\n")
        self.assertEqual(self.lines({TIER: 1, TIER2: 0}), [lines[0]])  # read from the stamp
        self.assertEqual(self.calls.count(TIER), 1)  # no second base run


if __name__ == "__main__":
    unittest.main()
