"""step_state.task_state_of: two reviewer FAIL verdicts make a task failed, one leaves it open."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import FAIL, TASK_STATE_FAILED, TASK_STATE_OPEN
from pipeline.step_state import task_state_of


class TaskStateOfTest(unittest.TestCase):
    def test_two_failed_reviews_make_the_task_failed(self):
        self.assertEqual(task_state_of([FAIL, FAIL], ""), TASK_STATE_FAILED)

    def test_one_failed_review_leaves_the_task_open(self):
        self.assertEqual(task_state_of([FAIL], ""), TASK_STATE_OPEN)


if __name__ == "__main__":
    unittest.main()
