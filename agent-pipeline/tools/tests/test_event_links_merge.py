"""Late merge batches pair with the dev DONE report by id: a batch's answers list holds the report id it covers; without a usable list the position reading decides."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import DEV, DONE, EV_DISPATCH, EV_REPORT, EVENT_ANSWERS_KEY
from pipeline.graph_merge_steps import late_batch

WAVE = 1
LATE_TASK = f"merge-w{WAVE}-late"


def report(rid, task):
    """A dev DONE report event with id `rid` for `task`."""
    return {"ev": EV_REPORT, "id": rid, "task": task, "role": DEV, "verdict": DONE}


def late_dispatch(tasks, answers=None):
    """A late merge dispatch covering `tasks`; `answers` is set only when given (None leaves the key absent)."""
    e = {"ev": EV_DISPATCH, "task": LATE_TASK, "tasks": tasks}
    if answers is not None:
        e[EVENT_ANSWERS_KEY] = answers
    return e


class LateBatchPairsByIdTest(unittest.TestCase):
    def test_batch_list_missing_last_done_id_starts_a_new_batch(self):
        # Arrange: t1 reported r1 and a batch then stands after it, but its list holds only the older id r0.
        evs = [report("r1", "t1"), late_dispatch(["t1"], answers=["r0"])]
        # Act
        suffix, tasks = late_batch(evs, f"w{WAVE}", ["t1"])
        # Assert: r1 is not covered, so t1 gets a new batch.
        self.assertEqual((suffix, tasks), ("-late2", ["t1"]))

    def test_batch_list_holding_last_done_id_counts_as_tried_with_events_reordered(self):
        # Arrange: the batch comes before the report in the log, but its list holds r1.
        evs = [late_dispatch(["t1"], answers=["r1"]), report("r1", "t1")]
        # Act
        suffix, tasks = late_batch(evs, f"w{WAVE}", ["t1"])
        # Assert: the batch is tried, so its ladder continues under its own id.
        self.assertEqual((suffix, tasks), ("-late", ["t1"]))

    def test_batch_without_answers_keeps_the_position_reading(self):
        # Arrange: no answers key; the batch stands after the report.
        evs = [report("r1", "t1"), late_dispatch(["t1"])]
        # Act
        suffix, tasks = late_batch(evs, f"w{WAVE}", ["t1"])
        # Assert: position reading counts it as tried.
        self.assertEqual((suffix, tasks), ("-late", ["t1"]))

    def test_batch_with_str_answers_keeps_the_position_reading(self):
        # Arrange: a re-run batch dispatch carries answers as a str, not a list; the batch stands after the report.
        evs = [report("r1", "t1"), late_dispatch(["t1"], answers="r1")]
        # Act
        suffix, tasks = late_batch(evs, f"w{WAVE}", ["t1"])
        # Assert: no extra late batch is dispatched.
        self.assertEqual((suffix, tasks), ("-late", ["t1"]))

    def test_task_without_dev_done_report_keeps_the_old_result(self):
        # Arrange: t1 has no dev DONE report; a batch covers it with no answers key.
        evs = [late_dispatch(["t1"])]
        # Act
        suffix, tasks = late_batch(evs, f"w{WAVE}", ["t1"])
        # Assert: the old reading counts the covering batch as tried.
        self.assertEqual((suffix, tasks), ("-late", ["t1"]))


if __name__ == "__main__":
    unittest.main()
