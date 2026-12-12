"""pr-ready check runs: check_runs reads every page of a commit's check runs and fails closed; red and pending name the runs that block a merge."""

import json
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_checkruns
from pipeline.pr_checkruns import CiReadError, check_runs, pending, red

SLUG = json.dumps({"nameWithOwner": "acme/app"})


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


class Fake:
    """Runner fake of pr_base._run: gh repo view answers SLUG, gh api answers API; every call is recorded."""

    def __init__(self, api=None, repo=None):
        self.api = api if api is not None else R(0, "")
        self.repo = repo if repo is not None else R(0, SLUG)
        self.calls = []

    def __call__(self, args, cwd, timeout=120):
        self.calls.append(args)
        return self.repo if args[:3] == ["gh", "repo", "view"] else self.api


def page(*runs):
    return json.dumps({"total_count": len(runs), "check_runs": list(runs)})


def run_row(name, status="completed", conclusion="success", app="github-actions"):
    """-> one check run as the API returns it (lower case values)."""
    return {"name": name, "status": status, "conclusion": conclusion, "app": {"slug": app}}


def rows_of(*runs):
    """-> the normalized rows check_runs gives for RUNS (upper case values), the input of red and pending."""
    return check_runs("/repo", "sha-b", run=Fake(api=R(0, page(*runs))))


class CheckRunsRead(unittest.TestCase):
    def test_two_pages_merge_into_one_list(self):
        api = R(0, page(run_row("ci", conclusion="success")) + "\n" + page(run_row("lint", status="in_progress", conclusion="")))
        rows = check_runs("/repo", "sha-b", run=Fake(api=api))
        self.assertEqual(
            rows,
            [
                {"name": "ci", "app": "github-actions", "status": "COMPLETED", "conclusion": "SUCCESS"},
                {"name": "lint", "app": "github-actions", "status": "IN_PROGRESS", "conclusion": ""},
            ],
        )

    def test_calls_the_commit_check_runs_endpoint_paginated(self):
        run = Fake(api=R(0, page()))
        check_runs("/repo", "sha-b", run=run)
        self.assertEqual(run.calls[0], ["gh", "repo", "view", "--json", "nameWithOwner"])
        self.assertEqual(
            run.calls[1],
            ["gh", "api", "repos/acme/app/commits/sha-b/check-runs", "--paginate", "-X", "GET", "-f", f"per_page={pr_checkruns.CHECK_RUNS_PER_PAGE}"],
        )

    def test_http_error_raises_ci_read_error(self):
        with self.assertRaisesRegex(CiReadError, "check-runs failed"):
            check_runs("/repo", "sha-b", run=Fake(api=R(1, "", "HTTP 503")))

    def test_empty_sha_raises_without_calling_gh(self):
        run = Fake()
        with self.assertRaisesRegex(CiReadError, "head commit"):
            check_runs("/repo", "", run=run)
        self.assertEqual(run.calls, [])

    def test_non_json_raises_ci_read_error(self):
        with self.assertRaisesRegex(CiReadError, "no JSON"):
            check_runs("/repo", "sha-b", run=Fake(api=R(0, "<html>")))

    def test_json_without_check_runs_raises_ci_read_error(self):
        with self.assertRaisesRegex(CiReadError, "no check_runs"):
            check_runs("/repo", "sha-b", run=Fake(api=R(0, json.dumps({"message": "Not Found"}))))

    def test_unknown_repo_slug_raises_ci_read_error(self):
        with self.assertRaisesRegex(CiReadError, "nameWithOwner"):
            check_runs("/repo", "sha-b", run=Fake(repo=R(0, "{}")))

    def test_non_dict_check_run_raises_ci_read_error(self):
        api = R(0, json.dumps({"check_runs": [run_row("ci"), "garbage"]}))
        with self.assertRaisesRegex(CiReadError, "bad check run"):
            check_runs("/repo", "sha-b", run=Fake(api=api))


class RedAndPending(unittest.TestCase):
    def test_failed_codeql_names_codeql(self):
        runs = rows_of(run_row("ci"), run_row("CodeQL", conclusion="failure", app="github-advanced-security"))
        self.assertEqual(red(runs), ["CodeQL"])

    def test_optional_codeql_is_not_red(self):
        runs = rows_of(run_row("ci"), run_row("CodeQL", conclusion="failure", app="github-advanced-security"))
        self.assertEqual(red(runs, optional=["CodeQL"]), [])

    def test_cancelled_run_is_red(self):
        self.assertEqual(red(rows_of(run_row("ci", conclusion="cancelled"))), ["ci"])

    def test_cancelled_run_superseded_by_success_is_not_red(self):
        self.assertEqual(red(rows_of(run_row("ci", conclusion="cancelled"), run_row("ci"))), [])

    def test_cancelled_run_superseded_by_pending_run_is_not_red(self):
        runs = rows_of(run_row("ci", conclusion="cancelled"), run_row("ci", status="in_progress", conclusion=""))
        self.assertEqual(red(runs), [])

    def test_cancelled_run_superseded_by_failure_is_red_by_the_failure(self):
        self.assertEqual(red(rows_of(run_row("ci", conclusion="cancelled"), run_row("ci", conclusion="failure"))), ["ci"])

    def test_cancelled_run_of_another_name_stays_red(self):
        self.assertEqual(red(rows_of(run_row("lint", conclusion="cancelled"), run_row("ci"))), ["lint"])

    def test_completed_run_without_conclusion_is_red(self):
        runs = rows_of(run_row("ci", conclusion=""), run_row("lint"))
        self.assertEqual(red(runs), ["ci"])

    def test_success_and_skipped_are_not_red(self):
        self.assertEqual(red(rows_of(run_row("ci"), run_row("docs", conclusion="skipped"))), [])

    def test_pending_names_runs_not_completed(self):
        runs = rows_of(run_row("ci"), run_row("lint", status="queued", conclusion=""), run_row("docs", status="in_progress", conclusion=""))
        self.assertEqual(pending(runs), ["lint", "docs"])

    def test_optional_pending_run_is_skipped(self):
        runs = rows_of(run_row("lint", status="queued", conclusion=""))
        self.assertEqual(pending(runs, optional=["lint"]), [])


if __name__ == "__main__":
    unittest.main()
