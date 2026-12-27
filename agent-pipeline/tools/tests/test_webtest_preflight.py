"""The web-tester preflight lists the session's tools: no matching browser tool means the browser check is skipped (UNVERIFIED-WEB) and the fallback runs, never a dispatched session."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases_test, webskip
from pipeline.configuration import webtest_tools_missing
from tests.support.tmpdirs import tracked_mkdtemp

FAKE_NO_BROWSER = ["Bash", "Read", "mcp__filesystem__read"]
FAKE_WITH_BROWSER = ["Bash", "Read", "mcp__chrome-devtools__take_snapshot"]


class PreflightMatchTest(unittest.TestCase):
    def test_no_listed_tools_is_not_checked(self):
        self.assertEqual(webtest_tools_missing({}, None), [])

    def test_listed_tools_without_a_required_prefix_are_missing(self):
        self.assertEqual(webtest_tools_missing({}, FAKE_NO_BROWSER), ["mcp__chrome-devtools"])

    def test_empty_tool_list_is_missing(self):
        self.assertEqual(webtest_tools_missing({}, []), ["mcp__chrome-devtools"])

    def test_listed_tool_with_a_required_prefix_matches(self):
        self.assertEqual(webtest_tools_missing({}, FAKE_WITH_BROWSER), [])


class SkipLineToolsTest(unittest.TestCase):
    def test_skip_line_names_the_missing_tool_from_the_listing(self):
        line = webskip.line({"webtest_tools_listed": FAKE_NO_BROWSER}, "unit-a")
        self.assertIn("mcp__chrome-devtools", line)
        self.assertNotIn("no browser tools ()", line)


class PreflightPhaseTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.work = Path(self.d, ".work", "s")
        self.work.mkdir(parents=True)
        (self.work / "unit-a.md").write_text("Predicted paths: web/a.js\n", encoding="utf-8")
        self.a = SimpleNamespace(stage="s", dir=self.d, feature=None)
        self.tasks = [{"id": "unit-a", "wave": 1}]

    def steps(self, cfg):
        return [s for g in phases_test._web_test_phases(self.a, cfg, self.tasks, []) for s in g]

    def test_no_browser_tool_in_the_list_records_the_skip_and_no_session(self):
        cfg = {"webtest_tools_listed": FAKE_NO_BROWSER}
        steps = self.steps(cfg)
        self.assertEqual([s["agent"] for s in steps], ["script"])
        self.assertIn("ops_steps.py webskip", steps[0]["prompt"])
        self.assertIn("unit-a", steps[0]["prompt"])

    def test_no_browser_tool_runs_the_fallback_commands_instead(self):
        cfg = {"webtest_tools_listed": FAKE_NO_BROWSER, "webtest_fallback_cmd": ["make smoke", "make lint-ui"]}
        steps = self.steps(cfg)
        self.assertEqual([s["agent"] for s in steps], ["script", "script", "script"])
        self.assertEqual([s["prompt"] for s in steps[1:]], ["make smoke", "make lint-ui"])
        self.assertNotIn("web-tester", [s["agent"] for s in steps])

    def test_matching_browser_tool_dispatches_the_web_tester(self):
        steps = self.steps({"webtest_tools_listed": FAKE_WITH_BROWSER, "webtest_fallback_cmd": ["make smoke"]})
        self.assertEqual(steps[0]["agent"], "web-tester")
        self.assertNotIn("make smoke", [s["prompt"] for s in steps])

    def test_no_listing_keeps_the_dispatch(self):
        self.assertEqual(self.steps({})[0]["agent"], "web-tester")
