"""pipeline.pr_findings: the alerts of a PR split into new and old against the base, the off-status skip, the fail-closed block and the text helpers."""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_findings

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


def _diff(paths):
    """The `git diff --name-only -z` answer: NUL-terminated paths."""
    return (0, "".join(f"{p}\0" for p in paths), "")


def _dep(number, manifest, patched: str | None = "2.31.0", package="requests"):
    return {
        "number": number,
        "created_at": "2026-11-20T00:00:00Z",
        "html_url": f"u{number}",
        "security_advisory": {"ghsa_id": "GHSA-1", "severity": "high", "summary": "bad"},
        "security_vulnerability": {"first_patched_version": {"identifier": patched} if patched else None},
        "dependency": {"manifest_path": manifest, "package": {"name": package}},
    }


def _secret(number):
    return {
        "number": number,
        "secret_type": "github_token",
        "secret_type_display_name": "GitHub token",
        "html_url": f"https://github.com/o/r/security/secret-scanning/{number}",
    }


HEAD = "feature-x"


class PrAlertsTest(unittest.TestCase):
    def _run(self, answers):
        said: list[str] = []
        self.fake = FakeRun(answers)
        # the git diff goes through pr_base._git (gitx), not the injected run: route it to the same fake
        with mock.patch.object(pr_findings.pr_base, "_git", side_effect=lambda repo, *a: self.fake(["git", *a], repo)):
            result = pr_findings.pr_alerts(REPO, 7, "master", HEAD, run=self.fake, say=said.append)
        return result, said

    def test_pr_diff_is_base_against_pr_head_branch(self):
        answers = {"--name-only": _diff(["requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        self._run(answers)
        diff_calls = [(args, cwd) for args, cwd in self.fake.calls if args[:2] == ["git", "diff"]]
        self.assertEqual(len(diff_calls), 1)
        args, cwd = diff_calls[0]
        self.assertEqual(args[-1], f"master...{HEAD}")
        self.assertEqual(cwd, REPO)

    def test_pr_diff_missing_git_binary_fails_closed(self):
        # git not on PATH: gitx.run raises OSError; _git maps it to Blocked and _pr_diff answers None (new, not a crash)
        with mock.patch.object(pr_findings.pr_base.gitx, "run", side_effect=FileNotFoundError("git")):
            self.assertIsNone(pr_findings._pr_diff(REPO, "master", HEAD))

    def test_pr_diff_os_error_from_git_fails_closed(self):
        # _git raising OSError directly (not via gitx) must still answer None, not crash
        with mock.patch.object(pr_findings.pr_base, "_git", side_effect=OSError("git")):
            self.assertIsNone(pr_findings._pr_diff(REPO, "master", HEAD))

    def test_pr_alerts_does_not_raise_when_git_missing(self):
        answers = {"dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        self.fake = FakeRun(answers)
        with mock.patch.object(pr_findings.pr_base, "_git", side_effect=OSError("git")):
            result = pr_findings.pr_alerts(REPO, 7, "master", HEAD, run=self.fake, say=[].append)
        self.assertEqual(len(result["new"]), 1)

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
        self.assertEqual((result["new"], result["old"]), ([], []))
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

    def test_dependabot_manifest_in_pr_diff_is_new(self):
        answers = {"--name-only": _diff(["requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])

    def test_dependabot_manifest_not_in_pr_diff_is_old(self):
        answers = {"--name-only": _diff(["app/x.py"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        result, _ = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])

    def test_dependabot_same_manifest_name_in_other_dir_is_old(self):
        answers = {"--name-only": _diff(["services/api/requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        result, _ = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])

    def test_dependabot_unknown_diff_is_new(self):
        answers = {"--name-only": (1, "", "fatal: bad revision"), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])

    def test_dependabot_without_patched_version_is_old_and_said(self):
        answers = {"--name-only": _diff(["requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt", patched=None)])}
        result, said = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])
        self.assertEqual(len(said), 1)
        self.assertIn("no patched version", said[0])

    def test_dependabot_alert_without_path_stays_new(self):
        answers = {"--name-only": _diff(["requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "")])}
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])

    def test_dependabot_fixed_on_pr_head_is_old_and_said(self):
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([_dep(5, "requirements.txt")]),
            f"{HEAD}:requirements.txt": (0, "requests==2.31.0\n", ""),
        }
        result, said = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])
        self.assertIn("fixed on", said[0])

    def _two_range_dep(self):
        """An alert whose advisory has a second vulnerable range (>= 5.0, < 5.0.3) besides its own (< 4.2.10)."""
        alert = _dep(5, "requirements.txt", patched="4.2.10")
        alert["security_advisory"]["vulnerabilities"] = [
            {"package": {"name": "requests"}, "first_patched_version": {"identifier": "4.2.10"}},
            {"package": {"name": "requests"}, "first_patched_version": {"identifier": "5.0.3"}},
            {"package": {"name": "other"}, "first_patched_version": {"identifier": "9.9.9"}},
        ]
        return alert

    def test_dependabot_head_in_second_range_stays_new(self):
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([self._two_range_dep()]),
            f"{HEAD}:requirements.txt": (0, "requests==5.0.0\n", ""),
        }
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])

    def test_dependabot_head_past_every_range_is_old_and_said(self):
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([self._two_range_dep()]),
            f"{HEAD}:requirements.txt": (0, "requests==5.0.3\n", ""),
        }
        result, said = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])
        self.assertIn("fixed on", said[0])

    def test_dependabot_unknown_diff_stays_new_without_reading_manifest_even_when_patched(self):
        answers = {
            "--name-only": (1, "", "fatal: bad revision"),
            "dependabot/alerts": _ok([_dep(5, "requirements.txt")]),
            f"{HEAD}:requirements.txt": (0, "requests==2.31.0\n", ""),
        }
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])
        self.assertEqual([c for c, _ in self.fake.calls if c[1:2] == ["show"]], [])

    def test_secret_location_in_pr_diff_is_new(self):
        answers = {
            "--name-only": _diff(["app/cfg.py"]),
            "secret-scanning/alerts?state=open": _ok([_secret(9)]),
            "alerts/9/locations": _ok([{"type": "commit", "details": {"path": "app/cfg.py"}}]),
        }
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["github_token"])
        self.assertEqual(result["old"], [])

    def test_secret_location_not_in_pr_diff_is_old(self):
        answers = {
            "--name-only": _diff(["app/other.py"]),
            "secret-scanning/alerts?state=open": _ok([_secret(9)]),
            "alerts/9/locations": _ok([{"type": "commit", "details": {"path": "app/cfg.py"}}]),
        }
        result, _ = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["github_token"])

    def test_secret_locations_read_failure_is_new(self):
        answers = {
            "--name-only": _diff(["app/other.py"]),
            "secret-scanning/alerts?state=open": _ok([_secret(9)]),
            "alerts/9/locations": _fail(500),
        }
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["github_token"])
        self.assertEqual(result["old"], [])

    def test_secret_locations_bad_json_is_new(self):
        answers = {
            "--name-only": _diff(["app/other.py"]),
            "secret-scanning/alerts?state=open": _ok([_secret(9)]),
            "alerts/9/locations": (0, "not json", ""),
        }
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["github_token"])
        self.assertEqual(result["old"], [])

    def test_secret_scanning_off_is_skipped(self):
        answers = {"secret-scanning/alerts?state=open": _fail(403)}
        result, said = self._run(answers)
        self.assertEqual((result["new"], result["old"]), ([], []))
        self.assertEqual(len(said), 1)

    def test_alert_urls_and_blocked_text(self):
        a = pr_findings.Alert("code-scanning", 1, "py/sql", "high", "app/db.py", 12, "tainted", "", "https://x/1")
        self.assertEqual(pr_findings.alert_urls([a], REPO), ["https://x/1"])
        text = pr_findings.blocked_text([a], REPO)
        self.assertIn("py/sql", text)
        self.assertIn("high", text)
        self.assertIn("app/db.py:12", text)
        self.assertIn("https://x/1", text)

    def test_pr_alerts_reads_no_review_comments_or_threads(self):
        # review comments are not alerts: the gate reads the alerts API only, never the PR comments or review threads
        answers = {"pulls/7/comments": _ok([_review_comment(31, "github-advanced-security", "Tainted SQL", "app/db.py", 12)])}
        result, _ = self._run(answers)
        self.assertEqual(result["new"], [])
        endpoints = [args[2] for args, _ in self.fake.calls]
        self.assertFalse([e for e in endpoints if "pulls/7/comments" in e or "graphql" in e])


def _review_comment(cid, login, body, path, line):
    return {"id": cid, "user": {"login": login}, "body": body, "path": path, "line": line, "html_url": f"https://github.com/o/r/pull/7#discussion_r{cid}"}


if __name__ == "__main__":
    unittest.main()
