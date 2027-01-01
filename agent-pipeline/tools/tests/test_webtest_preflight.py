"""The flags of a headless session or a browser of the host give it a browser: neither means the browser check is skipped (UNVERIFIED-WEB), never a dispatched session."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import browser_tools, phases_test
from pipeline.configuration import BROWSER_BINARIES, ENV_CLAUDE_FLAGS, SKIPPED
from pipeline.configuration.project_file import as_internal

BROWSER = {"mcpServers": {"chrome-devtools": {"command": "npx"}}}


def host(*programs):
    """-> a `which` of a host that has PROGRAMS and nothing else."""
    return lambda name: f"/usr/bin/{name}" if name in programs else None


def missing(flags):
    return browser_tools.missing({ENV_CLAUDE_FLAGS: flags}, host())


class ProbeTest(unittest.TestCase):
    def test_the_default_flags_give_no_browser_on_a_host_without_one(self):
        self.assertEqual(browser_tools.missing({}, host()), "mcp__chrome-devtools")

    def test_a_browser_of_the_host_is_enough_when_node_can_drive_it(self):
        for name in BROWSER_BINARIES:
            with self.subTest(name):
                self.assertEqual(browser_tools.missing({}, host("node", name)), "")
                self.assertEqual(browser_tools.missing({}, host(name)), "mcp__chrome-devtools")
        self.assertEqual(browser_tools.missing({}, host("node", "firefox")), "mcp__chrome-devtools")

    def test_the_first_browser_of_the_list_is_the_one(self):
        self.assertEqual(browser_tools.headless_browser(host("node", "chromium", "google-chrome")), "/usr/bin/google-chrome")

    def test_a_named_server_is_found_in_a_text_or_a_file(self):
        text = json.dumps(BROWSER, separators=(",", ":"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "mcp.json")
            path.write_text(text, encoding="utf-8")
            for given in (f"--mcp-config '{text}'", f"--mcp-config='{text}'", f"--mcp-config {path}", f"--mcp-config /no/such {path} --verbose"):
                with self.subTest(given):
                    self.assertEqual(missing(f"--strict-mcp-config {given}"), "")

    def test_another_server_or_a_broken_config_is_no_browser(self):
        for given in ('\'{"mcpServers": {"db": {}}}\'', "/no/such/file", "'{broken'", "'{\"mcpServers\": []}'"):
            with self.subTest(given):
                self.assertEqual(missing(f"--strict-mcp-config --mcp-config {given}"), "mcp__chrome-devtools")

    def test_servers_of_the_host_may_have_one(self):
        self.assertEqual(missing("--verbose"), "")


class PreflightPhaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name, ".work", "s")
        work.mkdir(parents=True)
        (work / "unit-a.md").write_text("Predicted paths: web/a.js\n", encoding="utf-8")
        self.a = SimpleNamespace(stage="s", dir=tmp.name, feature=None)

    def steps(self, flags, browser="", cfg=None):
        """The steps with the session FLAGS on a host whose browser is BROWSER, for a project with the settings CFG."""
        on_host = mock.patch.object(browser_tools, "headless_browser", return_value=browser)
        with on_host, mock.patch.dict(os.environ, {ENV_CLAUDE_FLAGS: flags}):
            return [s for g in phases_test._web_test_phases(self.a, cfg or {}, [{"id": "unit-a", "wave": 1}], []) for s in g]

    def test_no_browser_gives_one_script_step_that_records_the_skip(self):
        (step,) = self.steps("--strict-mcp-config")
        self.assertEqual((step["id"], step["agent"], step["ok"]), ("final-webtest", "script", {SKIPPED}))
        self.assertIn("ops_steps.py webskip", step["prompt"])
        self.assertIn("unit-a", step["prompt"])

    def test_a_project_with_its_own_browser_tests_gets_no_session_on_any_host(self):
        for data in ({"webtest_tools_available": False}, {"ui": {"own_browser_tests": True}}):  # the old file and the new form
            for flags, browser in (("--strict-mcp-config", "/usr/bin/chromium"), ("--verbose", ""), ("--strict-mcp-config", "")):
                with self.subTest(data, flags=flags, browser=browser):
                    (step,) = self.steps(flags, browser, as_internal(data))
                    self.assertEqual((step["id"], step["agent"], step["ok"]), ("final-webtest", "script", {SKIPPED}))
                    self.assertIn("the project's own checks", step["why"])
        self.assertEqual(self.steps("--strict-mcp-config", "/usr/bin/chromium", as_internal({"ui": {"own_browser_tests": False}}))[0]["agent"], "web-tester")

    def test_a_browser_dispatches_the_web_tester(self):
        self.assertEqual(self.steps(f"--strict-mcp-config --mcp-config '{json.dumps(BROWSER)}'")[0]["agent"], "web-tester")
        self.assertEqual(self.steps("--strict-mcp-config", "/usr/bin/chromium")[0]["agent"], "web-tester")


if __name__ == "__main__":
    unittest.main()
