"""Parity of the task round rule: cli_wave_status._task_state and step_state.task_step give the same state for the same events."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave_status, step_state
from pipeline.configuration import DEV, EV_REPORT, EV_RETRY, EV_SKIP, FAIL, MERGER, PASS, REVIEWER, TASK_STATE_DONE, TASK_STATE_FAILED, TASK_STATE_OPEN

TASK = "t1"


def _report(role, verdict):
    return {"ev": EV_REPORT, "task": TASK, "role": role, "verdict": verdict}


FIXTURES = {
    "dev DONE then reviewer FAIL x3": (
        [_report(DEV, "DONE"), _report(REVIEWER, FAIL), _report(REVIEWER, FAIL), _report(REVIEWER, FAIL)],
        TASK_STATE_FAILED,
    ),
    "dev DONE then reviewer FAIL x2": ([_report(DEV, "DONE"), _report(REVIEWER, FAIL), _report(REVIEWER, FAIL)], TASK_STATE_FAILED),
    "reviewer PASS": ([_report(DEV, "DONE"), _report(REVIEWER, PASS)], TASK_STATE_DONE),
    "skip": ([{"ev": EV_SKIP, "task": TASK}], TASK_STATE_DONE),
    "retry after FAIL": (
        [_report(DEV, "DONE"), _report(REVIEWER, FAIL), _report(REVIEWER, FAIL), {"ev": EV_RETRY, "task": TASK}, _report(DEV, "DONE")],
        TASK_STATE_OPEN,
    ),
    "merger FAIL": ([_report(DEV, "DONE"), _report(MERGER, FAIL)], TASK_STATE_FAILED),
    "merger PASS": ([_report(DEV, "DONE"), _report(REVIEWER, PASS), _report(MERGER, PASS)], TASK_STATE_DONE),
}


class StepStateParity(unittest.TestCase):
    def test_cli_wave_and_step_state_agree_on_every_fixture(self):
        for name, (events, expected) in FIXTURES.items():
            with self.subTest(fixture=name):
                cli_state = cli_wave_status._task_state(events)
                step_state_state = step_state.task_step(events, TASK).state
                self.assertEqual(cli_state, step_state_state)
                self.assertEqual(cli_state, expected)


if __name__ == "__main__":
    unittest.main()
