"""Later-clear: clear_later_notes removes exactly the cleared bullets, keeps the rest, writes only on a change, and a second run removes nothing."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import plan_later_clear
from pipeline.configuration import LATER_NOTES_PATH
from tests.support.tmpdirs import tracked_mkdtemp

DATE = "2026-12-12"
HEADER = "# Later notes\n"
CLEARED = [
    f"- {DATE} a dev task whose Done line writes a report file in the main checkout cannot edit it.\n",
    f"- {DATE} the changed-test check runs every changed test file with the runner of the first Test line.\n",
    f"- {DATE} plan limits contradict: the plan check message says 20 tasks, the docs say 30 tasks.\n",
    f"- {DATE} replan from a single stage to a phased feature leaves the old TASKS.md in place.\n",
    f"- {DATE} phase conversion must keep planned work when the plan check forces phases.\n",
]
EFFICIENCY = f"- {DATE} plan efficiency check: add one overall check on how well a plan run used its work.\n"
NEEDLES = [
    "a dev task whose Done line writes a report file",
    "the changed-test check runs every changed test file",
    "plan limits contradict",
    "replan from a single stage to a phased feature",
    "phase conversion must keep planned work",
]
FIXTURE = [HEADER, CLEARED[0], CLEARED[1], EFFICIENCY, CLEARED[2], CLEARED[3], CLEARED[4]]


class LaterClearTest(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tracked_mkdtemp())
        self.later = self.ws / LATER_NOTES_PATH
        self.later.parent.mkdir(parents=True, exist_ok=True)
        self.later.write_text("".join(FIXTURE), encoding="utf-8")

    def _lines(self):
        return self.later.read_text(encoding="utf-8").splitlines(keepends=True)

    def test_clearing_the_five_needles_removes_five_bullets_and_keeps_efficiency(self):
        removed = plan_later_clear.clear_later_notes(self.ws, NEEDLES)
        self.assertEqual(removed, 5)
        self.assertEqual(self._lines(), [HEADER, EFFICIENCY])

    def test_bullet_without_needle_is_kept(self):
        removed = plan_later_clear.clear_later_notes(self.ws, NEEDLES[:1])
        self.assertEqual(removed, 1)
        self.assertIn(EFFICIENCY, self._lines())
        self.assertIn(CLEARED[1], self._lines())

    def test_second_run_removes_nothing(self):
        plan_later_clear.clear_later_notes(self.ws, NEEDLES)
        after_first = self._lines()
        self.assertEqual(plan_later_clear.clear_later_notes(self.ws, NEEDLES), 0)
        self.assertEqual(self._lines(), after_first)

    def test_file_is_not_written_when_nothing_matches(self):
        stamp = 1_000_000_000
        os.utime(self.later, (stamp, stamp))
        self.assertEqual(plan_later_clear.clear_later_notes(self.ws, ["no such cleared item"]), 0)
        self.assertEqual(os.stat(self.later).st_mtime_ns, stamp * 1_000_000_000)

    def test_empty_needle_is_rejected_and_file_is_kept(self):
        with self.assertRaises(ValueError):
            plan_later_clear.clear_later_notes(self.ws, [""])
        self.assertEqual(self._lines(), FIXTURE)

    def test_missing_later_file_clears_nothing(self):
        self.later.unlink()
        self.assertEqual(plan_later_clear.clear_later_notes(self.ws, NEEDLES), 0)
        self.assertFalse(self.later.exists())

    def test_main_removes_the_matched_bullets_in_the_workspace(self):
        code = plan_later_clear.main(["--match", NEEDLES[0], "--match", NEEDLES[4]], workspace=self.ws)
        self.assertEqual(code, 0)
        self.assertEqual(self._lines(), [HEADER, CLEARED[1], EFFICIENCY, CLEARED[2], CLEARED[3]])


if __name__ == "__main__":
    unittest.main()
