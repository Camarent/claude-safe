"""The flags of a headless session decide whether it has browser tools: none means the browser check is skipped (UNVERIFIED-WEB), never a dispatched session."""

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
from pipeline.configuration import ENV_CLAUDE_FLAGS, SKIPPED

BROWSER = {"mcpServers": {"chrome-devtools": {"command": "npx"}}}


def missing(flags):
    return browser_tools.missing({ENV_CLAUDE_FLAGS: flags})


class ProbeTest(unittest.TestCase):
    def test_the_default_flags_give_no_browser(self):
        self.assertEqual(browser_tools.missing({}), "mcp__chrome-devtools")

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

    def steps(self, flags):
        with mock.patch.dict(os.environ, {ENV_CLAUDE_FLAGS: flags}):
            return [s for g in phases_test._web_test_phases(self.a, {}, [{"id": "unit-a", "wave": 1}], []) for s in g]

    def test_no_browser_gives_one_script_step_that_records_the_skip(self):
        (step,) = self.steps("--strict-mcp-config")
        self.assertEqual((step["id"], step["agent"], step["ok"]), ("final-webtest", "script", {SKIPPED}))
        self.assertIn("ops_steps.py webskip", step["prompt"])
        self.assertIn("unit-a", step["prompt"])

    def test_a_browser_dispatches_the_web_tester(self):
        self.assertEqual(self.steps(f"--strict-mcp-config --mcp-config '{json.dumps(BROWSER)}'")[0]["agent"], "web-tester")


if __name__ == "__main__":
    unittest.main()
