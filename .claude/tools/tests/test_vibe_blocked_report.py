"""A vibe run that ends 'vibe blocked' with no rerun on claude (the usage-limit fallback) leaves an ESCALATE report, so the driver retries and does not ask the lead."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import provider_vibe, providers, routed_session
from pipeline import session as session_mod
from pipeline.configuration import CLAUDE_PROVIDER, VIBE_BLOCKED_MARK, VIBE_TURN_CAP_MARK

ROW = {"role": "dev", "tier": 2, "provider": "vibe", "model": "m"}
BLOCKED = {"provider": "vibe", "clean_failure": True, "error": VIBE_BLOCKED_MARK + ": approvals", "result": VIBE_BLOCKED_MARK + ": approvals", "stopped": ""}


class BlockedReport(unittest.TestCase):
    def _limit_run(self, vibe_res):
        claude_session = mock.patch.object(session_mod, "session", return_value={"provider": CLAUDE_PROVIDER})
        route = mock.patch.object(providers, "route", return_value={**ROW, "provider": CLAUDE_PROVIDER})
        fb = mock.patch.object(providers, "fallback_route", return_value=ROW)
        vibe = mock.patch.object(routed_session, "_vibe_run", return_value=vibe_res)
        for p in (route, fb, vibe):
            p.start()
            self.addCleanup(p.stop)
        m = claude_session.start()
        self.addCleanup(claude_session.stop)
        routed_session.session(["-p"], "/cwd", role="dev", tier=2)
        return m.call_args.kwargs["on_limit"]({"result": "limit"})

    def test_blocked_fallback_run_writes_an_escalate_report(self):
        res = self._limit_run(BLOCKED)
        self.assertTrue(res["result"].startswith("VERDICT: ESCALATE\n"))
        self.assertIn(VIBE_BLOCKED_MARK, res["result"])
        self.assertEqual(res["fallback"], "usage-limit")

    def test_a_run_that_hits_max_turns_with_no_report_escalates_not_unreported(self):
        # fake vibe run: exit 0, an export with steps but no final answer (the turn cap), no report file
        capped = provider_vibe._outcome(ROW, {"seconds": 3, "rc": 0, "export": {"steps": 40}, "err": ""}, 0, "/cwd", None, (), False, dict)
        res = self._limit_run(capped)
        self.assertTrue(res["result"].startswith("VERDICT: ESCALATE\n"))
        self.assertIn(VIBE_TURN_CAP_MARK, res["result"])

    def test_a_good_fallback_run_is_unchanged(self):
        good = {"provider": "vibe", "clean_failure": False, "result": "done", "stopped": ""}
        self.assertEqual(self._limit_run(good)["result"], "done")

    def test_a_clean_non_blocked_failure_comes_back_unchanged(self):
        bad = {"provider": "vibe", "clean_failure": True, "error": "vibe config: boom", "result": "", "stopped": ""}
        res = self._limit_run(bad)
        self.assertEqual(res["result"], "")
        self.assertEqual(res["error"], "vibe config: boom")


if __name__ == "__main__":
    unittest.main()
