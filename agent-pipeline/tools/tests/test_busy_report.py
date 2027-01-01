"""pipeline/metrics.py busy_report: wall time and busy average from stage event records (synthetic data)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import metrics


def dispatch(id_, t):
    return {"ev": "dispatch", "id": id_, "task": "t1", "role": "dev", "t": t}


def report(id_, t):
    return {"ev": "report", "id": id_, "task": "t1", "role": "dev", "verdict": "DONE", "t": t}


class BusyReportTest(unittest.TestCase):
    def test_busy_average_is_sum_of_step_spans_over_wall(self):
        # step a1 runs 100..130 (30 s), step a2 runs 110..200 (90 s); wall 100..200 (100 s); busy 120 s
        events = [dispatch("a1", 100), dispatch("a2", 110), report("a1", 130), report("a2", 200)]
        wall, busy = metrics.busy_report(events)
        self.assertEqual(wall, 100)
        self.assertAlmostEqual(busy, 1.2)

    def test_sum_not_max_of_step_spans(self):
        events = [dispatch("a1", 0), report("a1", 50), dispatch("a2", 50), report("a2", 100)]
        _, busy = metrics.busy_report(events)
        self.assertAlmostEqual(busy, 1.0)

    def test_dispatch_without_report_is_not_counted(self):
        events = [dispatch("a1", 0), report("a1", 10), dispatch("a2", 5)]
        self.assertEqual(metrics.busy_report(events), (10, 1.0))

    def test_report_without_dispatch_is_not_counted(self):
        self.assertEqual(metrics.busy_report([report("a9", 40), dispatch("a1", 0), report("a1", 10)]), (10, 1.0))

    def test_events_without_t_are_not_counted(self):
        events = [{"ev": "dispatch", "id": "a1"}, report("a1", 10), dispatch("a2", 0), {"ev": "report", "id": "a2"}]
        self.assertEqual(metrics.busy_report(events), (0.0, 0.0))

    def test_empty_log_gives_zero(self):
        self.assertEqual(metrics.busy_report([]), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
