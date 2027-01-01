"""A browser check that reported BLOCKED for missing browser tools is not re-dispatched: it becomes the UNVERIFIED-WEB skip."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases_test
from pipeline.configuration import ENV_CLAUDE_FLAGS
from pipeline.phases_test import _no_browser_tools
from tests.support.tmpdirs import tracked_mkdtemp

NO_TOOLS_TEXT = "VERDICT: BLOCKED\nNo browser tools in this session: the UI was not checked.\n"
OTHER_TEXT = "VERDICT: BLOCKED\nThe browser tool returned an error.\n"


class FallbackTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {ENV_CLAUDE_FLAGS: "--verbose"})  # a session with the servers of the host
        env.start()
        self.addCleanup(env.stop)
        self.d = tracked_mkdtemp()
        self.work = Path(self.d, ".work", "s")
        self.work.mkdir(parents=True)
        (self.work / "unit-a.md").write_text("Predicted paths: web/a.js\n", encoding="utf-8")
        self.a = SimpleNamespace(stage="s", dir=self.d, feature=None)
        self.tasks = [{"id": "unit-a", "wave": 1}]

    def blocked_evs(self, text):
        report = Path(self.d, "report-final-webtest-BLOCKED.md")
        report.write_text(text, encoding="utf-8")
        return [{"ev": "report", "task": "final-webtest", "verdict": "BLOCKED", "file": str(report)}]

    def steps(self, cfg, evs):
        return [s for g in phases_test._web_test_phases(self.a, cfg, self.tasks, evs) for s in g]

    def test_no_tools_block_records_the_skip(self):
        got = self.steps({}, self.blocked_evs(NO_TOOLS_TEXT))
        self.assertEqual([s["id"] for s in got], ["final-webtest", "final-webtest-2", "final-webtest-stop"])
        self.assertEqual(got[1]["agent"], "script")
        self.assertIn("ops_steps.py webskip", got[1]["prompt"])
        self.assertIn("unit-a", got[1]["prompt"])

    def test_other_block_reason_still_gets_the_recheck(self):
        # decoy: a BLOCKED report without the no-tools marker is re-dispatched, never skipped
        got = self.steps({}, self.blocked_evs(OTHER_TEXT))
        self.assertEqual([s["id"] for s in got], ["final-webtest", "final-webtest-2", "final-webtest-stop"])
        recheck = got[1]
        self.assertEqual(recheck["agent"], "web-tester")
        self.assertEqual(recheck["ok"], {"PASS"})

    def test_marker_matches_the_wording_case_insensitively(self):
        report = Path(self.d, "report.md")
        report.write_text("No Browser Tools here\n", encoding="utf-8")
        self.assertTrue(_no_browser_tools(str(report)))
        self.assertFalse(_no_browser_tools(str(Path(self.d, "missing.md"))))


if __name__ == "__main__":
    unittest.main()
