"""Named settings: session row field names and the Haiku context fill (model, turn cap) with env overrides."""

import importlib
import os
import sys
import unittest
from unittest import mock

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


HAIKU_ENV = ("HAIKU_CONTEXT_MODEL", "HAIKU_CONTEXT_TURNS")


def _reload_with(env, unset=HAIKU_ENV):
    # reload under a patched env; patch.dict restores the caller's env on exit
    with mock.patch.dict(os.environ, env):
        for name in unset:
            os.environ.pop(name, None)
        return importlib.reload(limits)


class SessionFieldNames(unittest.TestCase):
    def test_each_session_field_has_a_named_string(self):
        for name, value in SESS_NAMES.items():
            self.assertEqual(getattr(limits, name), value, name)


class HaikuContextSettings(unittest.TestCase):
    def setUp(self):
        self.addCleanup(importlib.reload, limits)

    def test_defaults_are_haiku_and_six_turns(self):
        mod = _reload_with({})
        self.assertEqual(mod.HAIKU_CONTEXT_MODEL, limits.MODEL_HAIKU)
        self.assertEqual(mod.HAIKU_CONTEXT_TURNS, 6)

    def test_env_override_sets_model_and_turns(self):
        mod = _reload_with({"HAIKU_CONTEXT_MODEL": "sonnet", "HAIKU_CONTEXT_TURNS": "9"}, unset=())
        self.assertEqual(mod.HAIKU_CONTEXT_MODEL, "sonnet")
        self.assertEqual(mod.HAIKU_CONTEXT_TURNS, 9)

    def test_decoy_env_name_does_not_change_them(self):
        base = _reload_with({})
        default_model, default_turns = base.HAIKU_CONTEXT_MODEL, base.HAIKU_CONTEXT_TURNS
        mod = _reload_with({"HAIKU_CONTEXT_MODEL_X": "opus", "HAIKU_CONTEXT_TURN": "99"}, unset=())
        self.assertEqual((mod.HAIKU_CONTEXT_MODEL, mod.HAIKU_CONTEXT_TURNS), (default_model, default_turns))


if __name__ == "__main__":
    unittest.main()
