"""claude.session routing: a claude-provider route row runs the session on the claude path, a vibe row runs it through provider_vibe."""

import datetime
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, providers
from pipeline import session as routing

TODAY = datetime.date(2026, 12, 1)
CLAUDE_ROW = {"role": "dev", "tier": 2, "provider": "claude", "model": "", "effort": "", "max_turns": None, "budget": None, "timeout": None}
VIBE_ROW = {"role": "dev", "tier": 2, "provider": "vibe", "model": "mistral-large", "effort": "medium", "max_turns": 40, "budget": 0.5, "timeout": 900}
SESSION_ARGS = ["-p", "--model", "haiku", "--", "PROMPT"]
CLAIMED_CLAUDE = {"provider": "claude", "model": "haiku", "stopped": "", "fallback": None}
CLAIMED_VIBE = {"provider": "vibe", "model": "mistral-large", "clean_failure": False, "error": "", "stopped": ""}


class SessionRouting(unittest.TestCase):
    def setUp(self):
        self.claude_path = mock.patch.object(routing, "_claude_session", return_value=CLAIMED_CLAUDE)
        self.vibe_path = mock.patch.object(routing, "_vibe_session", return_value=CLAIMED_VIBE)
        self.mock_claude = self.claude_path.start()
        self.mock_vibe = self.vibe_path.start()
        self.addCleanup(self.claude_path.stop)
        self.addCleanup(self.vibe_path.stop)

    def _route(self, row):
        patch = mock.patch.object(providers, "route", return_value=row)
        patch.start()
        self.addCleanup(patch.stop)

    def test_claude_row_runs_the_claude_path(self):
        self._route(CLAUDE_ROW)
        res = claude.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res, CLAIMED_CLAUDE)
        self.mock_claude.assert_called_once()
        self.mock_vibe.assert_not_called()

    def test_vibe_row_runs_the_vibe_path(self):
        self._route(VIBE_ROW)
        res = claude.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res, CLAIMED_VIBE)
        self.mock_vibe.assert_called_once()
        self.assertIs(self.mock_vibe.call_args.args[0], VIBE_ROW)
        self.mock_claude.assert_not_called()

    def test_session_stays_importable_and_patchable_from_claude(self):
        self.assertTrue(callable(claude.session))
        replacement = mock.Mock(return_value={"provider": "claude"})
        with mock.patch.object(claude, "session", replacement):
            self.assertIs(claude.session, replacement)
        self.assertIsNot(claude.session, replacement)


if __name__ == "__main__":
    unittest.main()
