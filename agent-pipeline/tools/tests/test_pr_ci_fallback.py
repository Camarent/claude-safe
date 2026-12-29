"""pr-ready CI read when the check runs answer 403: the workflow runs of the head stand in, zero runs stay "no checks reported", and any other check-runs failure is still a CiReadError."""

import json
import os
import sys
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checkruns, pr_checks, pr_ready
from pipeline.configuration import GH_CHECKS_PENDING_RC
from pipeline.configuration.pr_gates import CHECK_RUNS_FALLBACK_NOTE
from pipeline.pr_wait import SystemClock

FORBIDDEN = "gh: Resource not accessible by integration (HTTP 403)"
SLUG = json.dumps({"nameWithOwner": "acme/app"})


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


def runs(*rows):
    """-> the `gh run list --json` answer of ROWS given as (name, status, conclusion)."""
    return R(0, json.dumps([{"name": n, "status": s, "conclusion": c, "startedAt": "", "databaseId": 1} for n, s, c in rows]))


class CheckRunsFallbackTest(unittest.TestCase):
    def head(self, table):
        with mock.patch.object(pr_base, "run", fake({"gh repo view": R(0, SLUG), **table})):
            return pr_checks.pr_checks(".", {}, "br", sha="sha")

    def test_403_with_green_workflow_runs_is_green_and_named(self):
        c = self.head({"gh api": R(1, "", FORBIDDEN), "gh run list": runs(("build", "completed", "success"))})
        self.assertEqual(c.returncode, 0)
        self.assertEqual(pr_ready._ci_note(".", {}, "br", c), f"checks green ({CHECK_RUNS_FALLBACK_NOTE})")

    def test_403_with_red_workflow_run_is_red(self):
        c = self.head({"gh api": R(1, "", FORBIDDEN), "gh run list": runs(("build", "completed", "failure"))})
        self.assertEqual(c.returncode, 1)
        self.assertIn("build", c.stdout)

    def test_403_with_pending_workflow_run_is_pending(self):
        c = self.head({"gh api": R(1, "", FORBIDDEN), "gh run list": runs(("build", "in_progress", ""))})
        self.assertEqual(c.returncode, GH_CHECKS_PENDING_RC)

    def test_403_with_no_workflow_runs_is_no_checks_reported_not_green(self):
        c = self.head({"gh api": R(1, "", FORBIDDEN), "gh run list": R(0, "[]")})
        self.assertEqual(c.returncode, 1)
        self.assertIn("no checks reported", c.stdout)

    def test_non_403_check_runs_failure_stays_ci_read_error(self):
        table = {"gh api": R(1, "", "gh: HTTP 500 server error"), "gh run list": runs(("build", "completed", "success"))}
        with (
            mock.patch.object(pr_base, "run", fake({"gh repo view": R(0, SLUG), **table})),
            self.assertRaises(pr_checkruns.CiReadError) as ctx,
        ):
            pr_checks._head_runs(".", {}, "sha")
        self.assertNotIsInstance(ctx.exception, pr_checkruns.CheckRunsForbiddenError)

    def test_403_fallback_is_recorded_only_when_used(self):
        table = {"gh api": R(1, "", FORBIDDEN), "gh run list": runs(("build", "completed", "success"))}
        fallback: list[str] = []
        with mock.patch.object(pr_base, "run", fake({"gh repo view": R(0, SLUG), **table})):
            rows = pr_checks._head_runs(".", {}, "sha", fallback)
        self.assertEqual([x["name"] for x in rows], ["build"])
        self.assertEqual(fallback, [CHECK_RUNS_FALLBACK_NOTE])

    def test_checks_read_without_403_has_no_source_note(self):
        table = {"gh api": R(0, json.dumps({"check_runs": []})), "gh run list": runs(("build", "completed", "success"))}
        c = self.head(table)
        self.assertEqual(c.returncode, 0)
        self.assertEqual(pr_ready._ci_note(".", {}, "br", c), "checks green")


class NoWaitClock(SystemClock):
    """A clock whose poll must never sleep: the first read of the checks is already final."""

    @staticmethod
    def monotonic() -> float:
        return 0.0

    @staticmethod
    def sleep(seconds) -> None:
        raise AssertionError(f"the checks wait slept {seconds} s on a final read")


class MasterMergedFallbackTest(unittest.TestCase):
    """The master-merged gate (_checks_wait) reads the checks through _pr_checks, so a 403 on the check runs decides from the Actions run list."""

    def wait(self, table):
        with mock.patch.object(pr_base, "run", fake({"gh repo view": R(0, SLUG), "gh pr view": R(0, json.dumps({"headRefOid": "sha"})), **table})):
            return pr_checks._checks_wait(".", {}, "br", NoWaitClock)

    def test_403_with_green_workflow_runs_passes_the_merge_wait(self):
        self.assertIsNone(self.wait({"gh api": R(1, "", FORBIDDEN), "gh run list": runs(("build", "completed", "success"))}))

    def test_403_with_red_workflow_run_blocks_the_merge_wait_naming_it(self):
        table = {"gh api": R(1, "", FORBIDDEN), "gh run list": runs(("build", "completed", "failure"))}
        with self.assertRaises(pr_base.BlockedError) as ctx:
            self.wait(table)
        self.assertIn("build", str(ctx.exception))

    def test_non_403_check_runs_failure_still_fails_closed_in_the_merge_wait(self):
        table = {"gh api": R(1, "", "gh: HTTP 500 server error"), "gh run list": runs(("build", "completed", "success"))}
        with self.assertRaises(pr_checkruns.CiReadError):
            self.wait(table)


if __name__ == "__main__":
    unittest.main()
