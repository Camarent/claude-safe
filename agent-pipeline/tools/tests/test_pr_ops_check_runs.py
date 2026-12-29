"""pr_ops reads the check runs of the PR head next to the workflow runs, with a fake command runner (no gh, no network)."""

import itertools
import json
import os
import sys
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checkruns, pr_checks, pr_ready, pr_wait


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


def fake(table):
    """Runner: the first table key that is a prefix of the space-joined command wins; default R(0)."""

    def run(args, cwd=None, timeout=120):
        line = " ".join(args)
        for k, v in table.items():
            if line.startswith(k):
                return v
        return R(0)

    return run


RUNS_GREEN = json.dumps([{"name": "ci", "status": "completed", "conclusion": "success"}])
CODEQL_RED = json.dumps([{"name": "CodeQL", "app": {"slug": "github-advanced-security"}, "status": "completed", "conclusion": "failure"}])
CODEQL_GREEN = json.dumps([{"name": "CodeQL", "app": {"slug": "github-advanced-security"}, "status": "completed", "conclusion": "success"}])
HEAD = {
    "gh pr view b --json headRefOid": R(0, '{"headRefOid": "sha"}'),
    "gh repo view": R(0, '{"nameWithOwner": "o/r"}'),
}


def checks(rows):
    """The check-runs API answer of one page with ROWS."""
    return R(0, json.dumps({"check_runs": rows}))


class CheckRunsTest(unittest.TestCase):
    def test_ci_error_class_is_the_pr_checkruns_one(self):
        self.assertIs(pr_checkruns.CiReadError, pr_checkruns.CiReadError)
        self.assertTrue(issubclass(pr_checkruns.CiReadError, pr_base.BlockedError))

    def test_failing_check_run_with_green_workflows_is_red(self):
        table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": checks(json.loads(CODEQL_RED))}
        with mock.patch.object(pr_base, "run", fake(table)):
            c = pr_checks.pr_checks(".", {}, "b")
            self.assertEqual((c.returncode, c.stdout), (1, "CodeQL"))
            self.assertEqual(pr_checks.failing(".", {}, "b"), ["CodeQL"])

    def test_green_check_run_and_workflows_pass(self):
        table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": checks(json.loads(CODEQL_GREEN))}
        with mock.patch.object(pr_base, "run", fake(table)):
            c = pr_checks.pr_checks(".", {}, "b")
            self.assertEqual((c.returncode, c.stdout), (0, ""))

    def test_checks_optional_check_run_does_not_block(self):
        table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": checks(json.loads(CODEQL_RED))}
        with mock.patch.object(pr_base, "run", fake(table)):
            c = pr_checks.pr_checks(".", {"checks_optional": ["CodeQL"]}, "b")
            self.assertEqual(c.returncode, 0)

    def test_completed_check_run_without_conclusion_is_red(self):
        rows = [{"name": "codecov/patch", "status": "completed", "conclusion": None}]
        table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": checks(rows)}
        with mock.patch.object(pr_base, "run", fake(table)):
            c = pr_checks.pr_checks(".", {}, "b")
            self.assertEqual((c.returncode, c.stdout), (1, "codecov/patch"))

    def test_unreadable_check_runs_raise_never_pass(self):
        for out in (R(1, "", "forbidden"), R(0, "nope"), R(0, '{"check_runs": 5}')):
            table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": out}
            with (
                mock.patch.object(pr_base, "run", fake(table)),
                self.assertRaises(pr_checkruns.CiReadError),
            ):
                pr_checks.pr_checks(".", {}, "b")

    def test_unreadable_check_runs_block_the_merge_wait(self):
        table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": R(1, "", "forbidden")}
        clock = SimpleNamespace(monotonic=itertools.count(0, 1).__next__, sleep=lambda s: None)
        with (
            mock.patch.object(pr_base, "run", fake(table)),
            self.assertRaises(pr_checkruns.CiReadError),
        ):
            pr_checks._checks_wait(".", {"pr_checks_timeout": 5}, "b", clock)

    def test_pending_check_run_keeps_the_wait_polling(self):
        pending = [{"name": "CodeQL", "status": "in_progress", "conclusion": None}]
        table = {**HEAD, "gh run list": R(0, RUNS_GREEN), "gh api": checks(pending)}
        clock = SimpleNamespace(monotonic=itertools.count(0, 3).__next__, sleep=lambda s: None)
        with (
            mock.patch.object(pr_wait, "time", clock),
            mock.patch.object(pr_base, "run", fake(table)),
            self.assertRaisesRegex(pr_base.BlockedError, "not finished after 5s"),
        ):
            pr_ready._draft_checks(".", {"pr_checks_timeout": 5}, "b")


if __name__ == "__main__":
    unittest.main()
