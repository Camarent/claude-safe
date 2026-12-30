"""A CONFLICTING stage PR gets one `gh pr update-branch` and a new mergeability poll; a failed or empty gh run-list read is retried once and never read as "no runs". Fake gh and fake clock only: no network, no sleep."""

import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checkruns, pr_checks, pr_findings, pr_ops
from pipeline.configuration.pr_gates import GH_READ_RETRIES
from pipeline.pr_base import BlockedError
from pipeline.pr_checks import CiReadError

CFG = {"ci_available": True, "pr_checks_timeout": 30}
GREEN = subprocess.CompletedProcess(["gh"], 0, "", "")
HEAD = "abc123"
NEW_HEAD = "def456"
RUN_ROW = '[{"name": "ci", "status": "completed", "conclusion": "success", "startedAt": "2026-01-01T00:00:00Z", "databaseId": 1}]'
SHA = "0123abcd"


class FakeClock:
    """The clock of the merge wait: sleep moves monotonic time forward, nothing waits."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ConflictingPrTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        self.mergeables = ["MERGEABLE"]
        self.heads = [HEAD]
        self.update_result = subprocess.CompletedProcess(["gh"], 0, "", "")
        self.enter(mock.patch.object(pr_base, "view", side_effect=self.view))
        self.enter(mock.patch.object(pr_base, "run", side_effect=self.fake_run))
        self.enter(mock.patch.object(pr_base, "merge_title", return_value="title"))
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_ops, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "pr_checks", return_value=GREEN))
        self.enter(mock.patch.object(pr_checks, "failing", return_value=[]))
        self.enter(mock.patch.object(pr_findings, "pr_alerts", return_value={"new": [], "old": []}))

    def enter(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def next_value(seq):
        """Pops the scripted answers in order; the last one repeats."""
        return seq.pop(0) if len(seq) > 1 else seq[0]

    def view(self, repo, br, field):
        if field == "mergeable":
            return self.next_value(self.mergeables)
        if field == "headRefOid":
            return self.next_value(self.heads)
        values = {"state": "OPEN", "isDraft": False, "number": 7, "baseRefName": "master", "createdAt": "2026-01-01T00:00:00Z"}
        return values[field]

    def fake_run(self, args, repo, *rest):
        self.calls.append(args)
        if args[:3] == ["gh", "pr", "update-branch"]:
            return self.update_result
        return subprocess.CompletedProcess(args, 0, "", "")

    def updates(self):
        return [c for c in self.calls if c[:3] == ["gh", "pr", "update-branch"]]

    def merges(self):
        return [c for c in self.calls if c[:3] == ["gh", "pr", "merge"]]

    def merge(self):
        return pr_ops._merge(self.tmp.name, self.tmp.name, CFG, "s", "b", clock=FakeClock())

    def test_conflicting_pr_gets_one_update_then_merges_on_the_moved_head(self):
        self.mergeables = ["CONFLICTING", "MERGEABLE"]
        self.heads = [HEAD, NEW_HEAD]
        self.merge()
        self.assertEqual(len(self.updates()), 1)
        self.assertEqual(len(self.merges()), 1)
        args = self.merges()[0]
        self.assertEqual(args[args.index("--match-head-commit") + 1], NEW_HEAD)

    def test_mergeable_pr_gets_no_update_branch(self):
        self.merge()
        self.assertEqual(self.updates(), [])
        self.assertEqual(len(self.merges()), 1)

    def test_failed_update_branch_blocks_with_gh_output(self):
        self.mergeables = ["CONFLICTING"]
        self.update_result = subprocess.CompletedProcess(["gh"], 1, "", "boom refused")
        with self.assertRaisesRegex(BlockedError, "boom refused") as ctx:
            self.merge()
        self.assertIn("is CONFLICTING: resolve it by hand, then skip master-merged", str(ctx.exception))
        self.assertEqual(self.merges(), [])

    def test_head_that_does_not_move_blocks_without_merge(self):
        self.mergeables = ["CONFLICTING"]
        self.heads = [HEAD]
        self.update_result = subprocess.CompletedProcess(["gh"], 0, "update queued", "")
        with self.assertRaisesRegex(BlockedError, "is CONFLICTING: resolve it by hand, then skip master-merged .*update queued.*did not move"):
            self.merge()
        self.assertEqual(self.merges(), [])

    def test_second_conflicting_blocks_with_resolve_by_hand_text(self):
        self.mergeables = ["CONFLICTING"]
        self.heads = [HEAD, NEW_HEAD]
        with self.assertRaisesRegex(BlockedError, "CONFLICTING: resolve it by hand"):
            self.merge()
        self.assertEqual(len(self.updates()), 1)
        self.assertEqual(self.merges(), [])


class GhRunListReadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.answers = []
        self.calls = []
        self.enter(mock.patch.object(pr_base, "run", side_effect=self.fake_run))

    def enter(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, args, repo, *rest):
        self.calls.append(args)
        rc, out, err = self.answers.pop(0)
        return subprocess.CompletedProcess(args, rc, out, err)

    def read(self):
        return pr_checks.ci_runs(self.tmp.name, SHA)

    def test_empty_stdout_is_retried_once_then_read(self):
        self.answers = [(0, "", ""), (0, RUN_ROW, "")]
        self.assertEqual(len(self.read()), 1)
        self.assertEqual(len(self.calls), 2)

    def test_transient_tls_marker_is_retried_once_then_read(self):
        self.answers = [(1, "", "net/http: TLS handshake timeout"), (0, RUN_ROW, "")]
        self.assertEqual(len(self.read()), 1)
        self.assertEqual(len(self.calls), 2)

    def test_second_empty_stdout_raises_and_is_never_no_runs(self):
        self.answers = [(0, "", ""), (0, "", "")]
        with self.assertRaises(CiReadError):
            self.read()
        self.assertEqual(len(self.calls), 2)

    def test_second_transient_failure_raises_ci_read_error(self):
        self.answers = [(1, "", "TLS handshake timeout"), (1, "", "TLS handshake timeout")]
        with self.assertRaises(CiReadError):
            self.read()
        self.assertEqual(len(self.calls), 2)

    def test_valid_empty_list_is_not_retried(self):
        self.answers = [(0, "[]", "")]
        self.assertEqual(self.read(), [])
        self.assertEqual(len(self.calls), 1)


class PrBaseRunRetryTest(unittest.TestCase):
    """pr_base.run retries a failed gh api read on a transient network marker, at most GH_READ_RETRIES times; the process call is faked."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.answers = []
        self.calls = []
        patcher = mock.patch.object(pr_base.subprocess, "run", side_effect=self.fake_subprocess)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_subprocess(self, args, **kwargs):
        self.calls.append(args)
        rc, out, err = self.answers[min(len(self.calls), len(self.answers)) - 1]
        return subprocess.CompletedProcess(args, rc, out, err)

    def run_once(self, args):
        return pr_base.run(args, self.tmp.name)

    def test_tls_handshake_timeout_then_success_gets_success(self):
        self.answers = [(1, "", "Get https://api.github.com: TLS handshake timeout"), (0, "{}", "")]
        r = self.run_once(["gh", "api", "repos/o/r/commits/abc/check-runs"])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(self.calls), 2)

    def test_persistent_transient_error_returns_last_result_after_the_bound(self):
        self.answers = [(1, "", "connection reset by peer")]
        r = self.run_once(["gh", "api", "repos/o/r"])
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(self.calls), 1 + GH_READ_RETRIES)

    def test_check_runs_explicit_get_tls_timeout_then_success_gets_success(self):
        self.answers = [
            (0, '{"nameWithOwner": "o/r"}', ""),
            (1, "", "Get https://api.github.com: TLS handshake timeout"),
            (0, '{"check_runs": []}', ""),
        ]
        self.assertEqual(pr_checkruns.check_runs("tmp", "abc"), [])
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(
            self.calls[2],
            ["gh", "api", "repos/o/r/commits/abc/check-runs", "--paginate", "-X", "GET", "-f", f"per_page={pr_checkruns.CHECK_RUNS_PER_PAGE}"],
        )

    def test_a_gh_view_or_list_is_retried_and_other_verbs_are_not(self):
        for args, tries in (
            (["gh", "pr", "view", "br", "--json", "state"], 1 + GH_READ_RETRIES),
            (["gh", "pr", "list", "--head", "br"], 1 + GH_READ_RETRIES),
            (["gh", "repo", "view", "--json", "nameWithOwner"], 1 + GH_READ_RETRIES),
            (["gh", "pr", "create", "--draft"], 1),
            (["gh", "pr", "merge", "br", "--squash"], 1),
        ):
            with self.subTest(args=args):
                self.calls.clear()
                self.answers = [(1, "", "TLS handshake timeout")]
                self.run_once(args)
                self.assertEqual(len([c for c in self.calls if c[0] == "gh"]), tries)

    def test_http_404_runs_once(self):
        self.answers = [(1, "", "HTTP 404: Not Found")]
        r = self.run_once(["gh", "api", "repos/o/r/code-scanning/alerts"])
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(self.calls), 1)

    def test_gh_api_write_runs_once_even_on_a_transient_error(self):
        self.answers = [(1, "", "TLS handshake timeout")]
        for args in (
            ["gh", "api", "-X", "POST", "repos/o/r/issues"],
            ["gh", "api", "--method=PATCH", "repos/o/r/pulls/1"],
            ["gh", "api", "repos/o/r/issues", "-f", "title=x"],
            ["gh", "api", "repos/o/r/issues", "--input", "body.json"],
            ["gh", "api", "-X", "GET", "repos/o/r/issues", "--input", "body.json"],
            ["gh", "api", "--method", "POST", "repos/o/r/issues", "-f", "title=x"],
        ):
            self.calls.clear()
            self.run_once(args)
            self.assertEqual(len(self.calls), 1, args)

    def test_other_commands_run_once_even_on_a_transient_error(self):
        self.answers = [(1, "", "TLS handshake timeout")]
        self.run_once(["git", "fetch", "origin"])
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
