"""pipeline.pr_findings: the alerts of a PR split into new and old against the base, the off-status skip, the fail-closed block and the text helpers."""

import json
import os
import subprocess
import sys
import unittest

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_findings  # noqa: E402 - sys.path set just above

PR_CREATED = "2026-11-10T12:00:00Z"
REPO = "/work/repo"


def _rule_alert(number, line, rule="py/sql", path="app/db.py", message="tainted query"):
    return {
        "number": number,
        "html_url": f"https://github.com/o/r/security/code-scanning/{number}",
        "rule": {"id": rule, "security_severity_level": "high", "help": "Avoid SQL built from input"},
        "most_recent_instance": {"location": {"path": path, "start_line": line}, "message": {"text": message}},
    }


class FakeRun:
    """Stands in for pr_base._run: answers each gh api endpoint by a substring key of its endpoint."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, args, cwd, timeout=None):
        self.calls.append((args, cwd))
        endpoint = args[2]
        for key, (rc, out, err) in self.answers.items():
            if key in endpoint:
                return subprocess.CompletedProcess(args, rc, out, err)
        return subprocess.CompletedProcess(args, 0, "[]", "")


def _ok(items):
    return (0, json.dumps(items), "")


def _fail(status):
    return (1, "", f"gh: Something went wrong (HTTP {status})")


class PrAlertsTest(unittest.TestCase):
    def _run(self, answers):
        said: list[str] = []
        result = pr_findings.pr_alerts(REPO, 7, "master", PR_CREATED, run=FakeRun(answers), say=said.append)
        return result, said

    def test_alert_on_base_and_pr_is_old_even_when_the_line_moved(self):
        answers = {
            "code-scanning/alerts?pr=": _ok([_rule_alert(1, line=12)]),
            "code-scanning/alerts?ref=": _ok([_rule_alert(2, line=10)]),
        }
        result, _ = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["py/sql"])

    def test_alert_only_on_pr_is_one_new(self):
        answers = {
            "code-scanning/alerts?pr=": _ok([_rule_alert(1, line=12, rule="py/xss", message="reflected")]),
            "code-scanning/alerts?ref=": _ok([_rule_alert(2, line=10)]),
        }
        result, _ = self._run(answers)
        self.assertEqual(len(result["new"]), 1)
        self.assertEqual(result["new"][0].rule, "py/xss")
        self.assertEqual(result["old"], [])

    def test_code_scanning_off_is_skipped_with_one_line(self):
        answers = {"code-scanning/alerts?": _fail(404)}
        result, said = self._run(answers)
        self.assertEqual(result, {"new": [], "old": []})
        self.assertEqual(len(said), 1)
        self.assertIn("404", said[0])

    def test_code_scanning_server_error_blocks(self):
        answers = {"code-scanning/alerts?pr=": _fail(500)}
        with self.assertRaises(pr_findings.FindingsReadError):
            self._run(answers)

    def test_code_scanning_bad_json_blocks(self):
        answers = {"code-scanning/alerts?pr=": (0, "not json", "")}
        with self.assertRaises(pr_findings.FindingsReadError):
            self._run(answers)

    def test_non_object_alert_entry_blocks(self):
        page = json.dumps([_rule_alert(1, line=3), 7])
        answers = {"code-scanning/alerts?pr=": (0, page, "")}
        with self.assertRaises(pr_findings.FindingsReadError):
            self._run(answers)

    def test_paginated_pages_are_all_read(self):
        page_1 = json.dumps([_rule_alert(1, line=3)])
        page_2 = json.dumps([_rule_alert(2, line=4, rule="py/xss", message="reflected")])
        answers = {
            "code-scanning/alerts?pr=": (0, page_1 + "\n" + page_2, ""),
        }
        result, _ = self._run(answers)
        self.assertEqual(len(result["new"]) + len(result["old"]), 2)

    def test_dependabot_created_after_pr_is_new(self):
        dep = {
            "number": 5,
            "created_at": "2026-11-20T00:00:00Z",
            "html_url": "u5",
            "security_advisory": {"ghsa_id": "GHSA-1", "severity": "high", "summary": "bad"},
            "dependency": {"manifest_path": "requirements.txt"},
        }
        answers = {"dependabot/alerts": _ok([dep])}
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])

    def test_dependabot_created_before_pr_is_old(self):
        dep = {
            "number": 5,
            "created_at": "2026-10-01T00:00:00Z",
            "html_url": "u5",
            "security_advisory": {"ghsa_id": "GHSA-1", "severity": "high", "summary": "bad"},
            "dependency": {"manifest_path": "requirements.txt"},
        }
        answers = {"dependabot/alerts": _ok([dep])}
        result, _ = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])

    def test_secret_scanning_off_is_skipped(self):
        answers = {"secret-scanning/alerts": _fail(403)}
        result, said = self._run(answers)
        self.assertEqual(result, {"new": [], "old": []})
        self.assertEqual(len(said), 1)

    def test_alert_urls_and_blocked_text(self):
        a = pr_findings.Alert("code-scanning", 1, "py/sql", "high", "app/db.py", 12, "tainted", "", "https://x/1")
        self.assertEqual(pr_findings.alert_urls([a], REPO), ["https://x/1"])
        text = pr_findings.blocked_text([a], REPO)
        self.assertIn("py/sql", text)
        self.assertIn("high", text)
        self.assertIn("app/db.py:12", text)
        self.assertIn("https://x/1", text)


if __name__ == "__main__":
    unittest.main()
