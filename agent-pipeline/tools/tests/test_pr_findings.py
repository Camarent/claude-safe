"""pipeline.pr_findings: the alerts of a PR split into new and old against the base, the off-status skip, the fail-closed block and the text helpers."""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_dep_fix, pr_findings

REPO = "/work/repo"


def _rule_alert(number, line, rule="py/sql", path="app/db.py", message="tainted query"):
    return {
        "number": number,
        "html_url": f"https://github.com/o/r/security/code-scanning/{number}",
        "rule": {"id": rule, "security_severity_level": "high", "help": "Avoid SQL built from input"},
        "most_recent_instance": {"location": {"path": path, "start_line": line}, "message": {"text": message}},
    }


class FakeRun:
    """Stands in for pr_base.run: answers each gh api endpoint by a substring key of its endpoint."""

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
    def _run(self, answers, fetch_rc=0):
        said: list[str] = []
        self.fake = FakeRun(answers)

        def git(repo, *a, timeout=None):
            # the git diff and the base fetch go through pr_base.git (gitx), not the injected run: route them to the same fake
            if "fetch" in a:
                return subprocess.CompletedProcess(["git", *a], fetch_rc, "", "")
            return self.fake(["git", *a], repo)

        with mock.patch.object(pr_findings.pr_base, "git", side_effect=git):
            result = pr_findings.pr_alerts(REPO, 7, "master", HEAD, run=self.fake, say=said.append)
        return result, said

    def test_pr_diff_is_against_fetched_origin_base_and_head(self):
        answers = {"--name-only": _diff(["requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        self._run(answers)
        diff_calls = [(args, cwd) for args, cwd in self.fake.calls if args[:2] == ["git", "diff"]]
        self.assertEqual(len(diff_calls), 1)
        args, cwd = diff_calls[0]
        self.assertEqual(args[-1], f"origin/master...{HEAD}")
        self.assertEqual(cwd, REPO)

    def test_base_fetch_failure_diffs_local_base_and_says(self):
        answers = {"--name-only": _diff(["requirements.txt"]), "dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        result, said = self._run(answers, fetch_rc=1)
        diff_calls = [args for args, _ in self.fake.calls if args[:2] == ["git", "diff"]]
        self.assertEqual(diff_calls[-1][-1], f"master...{HEAD}")
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertIn("not fetched", said[0])

    def test_pr_diff_missing_git_binary_fails_closed(self):
        # git not on PATH: gitx.run raises OSError; _git maps it to Blocked and _pr_diff answers None (new, not a crash)
        with mock.patch.object(pr_findings.pr_base.gitx, "run", side_effect=FileNotFoundError("git")):
            self.assertIsNone(pr_findings._pr_diff(REPO, "master", HEAD))

    def test_pr_diff_os_error_from_git_fails_closed(self):
        # _git raising OSError directly (not via gitx) must still answer None, not crash
        with mock.patch.object(pr_findings.pr_base, "git", side_effect=OSError("git")):
            self.assertIsNone(pr_findings._pr_diff(REPO, "master", HEAD))

    def test_pr_alerts_does_not_raise_when_git_missing(self):
        answers = {"dependabot/alerts": _ok([_dep(5, "requirements.txt")])}
        self.fake = FakeRun(answers)
        with mock.patch.object(pr_findings.pr_base, "git", side_effect=OSError("git")):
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
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([_dep(5, "requirements.txt")]),
            "origin/master:requirements.txt": (0, "numpy==1.0\n", ""),
        }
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

    def test_dependabot_already_vulnerable_on_base_is_old_and_said(self):
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([_dep(5, "requirements.txt")]),
            "origin/master:requirements.txt": (0, "requests==2.20.0\n", ""),
        }
        result, said = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])
        self.assertIn("vulnerable on origin/master", said[0])

    def test_an_exact_range_in_the_form_of_github_reads_like_a_double_equals(self):
        for spec in ("= 1.0", "== 1.0"):
            with self.subTest(spec=spec):
                self.assertEqual(pr_dep_fix._range_clauses(spec, "1.1"), pr_dep_fix._range_clauses("== 1.0", "1.1"))
                for base, held in (("1.0", True), ("0.9", False)):
                    with mock.patch.object(pr_dep_fix, "_versions_at", return_value=[base]):
                        self.assertEqual(pr_dep_fix.vulnerable_on_base("/r", "b", "requirements.txt", "x", [(spec, "1.1")]), held)

    def test_dependabot_base_not_definitely_vulnerable_stays_new(self):
        cases = {
            "base manifest unreadable": (1, "", "fatal: path does not exist"),
            "package not in base": (0, "numpy==1.0\n", ""),
            "base version non-numeric": (0, "requests==2.20.0rc1\n", ""),
            "base holds patched and vulnerable copies": (0, "requests==2.20.0\nrequests==2.31.0\n", ""),
            "base holds only the patched version": (0, "requests==2.31.0\n", ""),
        }
        for name, base_answer in cases.items():
            with self.subTest(name):
                answers = {
                    "--name-only": _diff(["requirements.txt"]),
                    "dependabot/alerts": _ok([_dep(5, "requirements.txt")]),
                    "origin/master:requirements.txt": base_answer,
                }
                result, _ = self._run(answers)
                self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
                self.assertEqual(result["old"], [])

    def _lower_bound_dep(self):
        """An alert whose only vulnerable range is '>= 5.0, < 5.0.3' (patched 5.0.3): versions below 5.0 are not vulnerable."""
        alert = _dep(5, "requirements.txt", patched="5.0.3")
        alert["security_vulnerability"]["vulnerable_version_range"] = ">= 5.0, < 5.0.3"
        return alert

    def test_dependabot_base_below_range_lower_bound_stays_new(self):
        # base 2.0 is below the patched 5.0.3 but outside the vulnerable range, so the PR adds the alert
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([self._lower_bound_dep()]),
            "origin/master:requirements.txt": (0, "requests==2.0\n", ""),
        }
        result, _ = self._run(answers)
        self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
        self.assertEqual(result["old"], [])

    def test_dependabot_base_inside_range_lower_bound_is_old_and_said(self):
        answers = {
            "--name-only": _diff(["requirements.txt"]),
            "dependabot/alerts": _ok([self._lower_bound_dep()]),
            "origin/master:requirements.txt": (0, "requests==5.0.1\n", ""),
        }
        result, said = self._run(answers)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])
        self.assertIn("vulnerable on origin/master", said[0])

    def test_dependabot_base_excluded_by_unparsed_range_text_stays_new(self):
        # text the clause regex drops (!= clause, pre-release suffix) fails closed: the alert stays new
        cases = {
            "!= clause excludes the base version": ("< 2.0, != 1.5", "2.0", "requests==1.5\n"),
            "pre-release suffix on the range bound": ("<= 2.0rc1", "2.1", "requests==2.0\n"),
        }
        for name, (vuln_range, patched, base_manifest) in cases.items():
            with self.subTest(name):
                alert = _dep(5, "requirements.txt", patched=patched)
                alert["security_vulnerability"]["vulnerable_version_range"] = vuln_range
                answers = {
                    "--name-only": _diff(["requirements.txt"]),
                    "dependabot/alerts": _ok([alert]),
                    "origin/master:requirements.txt": (0, base_manifest, ""),
                }
                result, _ = self._run(answers)
                self.assertEqual([a.rule for a in result["new"]], ["GHSA-1"])
                self.assertEqual(result["old"], [])

    def test_dependabot_diff_against_current_base_not_stale_merge_base(self):
        # stage-branch case: the manifest changed on the base after the branch was cut, so the diff against the
        # current origin/master does not list it and the alert is old; the stale local-base diff would list it
        diffs = {f"origin/master...{HEAD}": ["app/x.py"], f"master...{HEAD}": ["requirements.txt"]}
        fake = FakeRun({"dependabot/alerts": _ok([_dep(5, "requirements.txt")])})

        def git(repo, *a, timeout=None):
            if "fetch" in a:
                return subprocess.CompletedProcess(["git", *a], 0, "", "")
            if a and a[0] == "diff":
                return subprocess.CompletedProcess(["git", *a], 0, "".join(f"{p}\0" for p in diffs.get(a[-1], [])), "")
            return fake(["git", *a], repo)

        with mock.patch.object(pr_findings.pr_base, "git", side_effect=git):
            result = pr_findings.pr_alerts(REPO, 7, "master", HEAD, run=fake, say=[].append)
        self.assertEqual(result["new"], [])
        self.assertEqual([a.rule for a in result["old"]], ["GHSA-1"])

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
