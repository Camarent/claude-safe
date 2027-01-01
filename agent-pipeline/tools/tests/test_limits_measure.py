"""Named settings: session row field names."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import limits

SESS_NAMES = {
    "SESS_ESCALATION_REASON": "escalation_reason",
    "SESS_TURN_CAP": "turn_cap",
    "SESS_CAP_HIT": "cap_hit",
    "SESS_FALLBACK_COST": "fallback_cost",
    "SESS_LP_CALLS": "lp_calls",
    "SESS_SEARCH_CALLS": "search_calls",
    "SESS_TASK_TYPE": "task_type",
}


class SessionFieldNames(unittest.TestCase):
    def test_each_session_field_has_a_named_string(self):
        for name, value in SESS_NAMES.items():
            self.assertEqual(getattr(limits, name), value, name)


if __name__ == "__main__":
    unittest.main()
