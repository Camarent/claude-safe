"""pr-ready reads CI of the pushed head: while the PR head lags the local tip of its branch, the head is polled; a head that never catches up blocks and names both shas; a CI red text names the sha it read. Runs in a temp git repo with a fake gh."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checks, pr_ready, pr_wait
from pipeline.pr_base import BlockedError
from pipeline.pr_checks import CiRedError

BR = "stage/x"
RED = [{"name": "ci", "status": "completed", "conclusion": "failure"}]
GREEN = [{"name": "ci", "status": "completed", "conclusion": "success"}]


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


class FakeClock(pr_wait.SystemClock):
    """The clock of the head wait, passed as a class like SystemClock: sleep moves monotonic() on, so no real time passes. setUp resets `now`."""

    now = 0.0

    @staticmethod
    def monotonic() -> float:
        return FakeClock.now

    @staticmethod
    def sleep(seconds) -> None:
        FakeClock.now += seconds


class FakeGh:
    """The runner of pr_base.run. `heads` answers the PR head in order, the last one stays; `runs` maps a commit sha to its workflow runs."""

    def __init__(self, heads, runs):
        self.heads = list(heads)
        self.runs = runs
        self.calls = []

    def __call__(self, args, cwd=None, timeout=120, env=None):
        line = " ".join(args)
        self.calls.append(line)
        if line.startswith("gh pr view"):
            head = self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]
            return R(0, json.dumps({"headRefOid": head}))
        if line.startswith("gh run list"):
            sha = args[args.index("--commit") + 1] if "--commit" in args else ""
            return R(0, json.dumps(self.runs.get(sha, [])))
        if line.startswith("gh repo view"):
            return R(0, json.dumps({"nameWithOwner": "o/r"}))
        if line.startswith("gh api"):
            return R(0, json.dumps({"check_runs": []}))
        return R(0)


def git(d, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=d,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class PushedHeadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        FakeClock.now = 0.0
        git(self.d, "init", "-q")
        self.old = self.commit("first")
        self.tip = self.commit("pushed")
        git(self.d, "branch", BR, self.tip)

    def commit(self, msg):
        git(self.d, "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.d, "rev-parse", "HEAD")

    def use_gh(self, heads, runs):
        gh = FakeGh(heads, runs)
        patcher = mock.patch.object(pr_base, "run", gh)
        patcher.start()
        self.addCleanup(patcher.stop)
        return gh

    def test_stale_head_is_polled_until_pushed_head_then_green(self):
        gh = self.use_gh([self.old, self.old, self.tip], {self.old: RED, self.tip: GREEN})
        checks = pr_ready._draft_checks(self.d, {}, BR, clock=FakeClock)
        self.assertEqual(checks.returncode, 0)
        self.assertGreater(FakeClock.now, 0)
        self.assertFalse([c for c in gh.calls if c.startswith("gh run list") and self.old in c])

    def test_head_that_never_catches_up_blocks_naming_both_shas(self):
        self.use_gh([self.old], {})
        with self.assertRaises(BlockedError) as cm:
            pr_ready._draft_checks(self.d, {"pr_checks_timeout": 60}, BR, clock=FakeClock)
        self.assertIn(self.old, str(cm.exception))
        self.assertIn(self.tip, str(cm.exception))

    def test_ci_red_text_names_the_sha_it_read(self):
        self.use_gh([self.tip], {self.tip: RED})
        checks = pr_checks.pr_checks(self.d, {}, BR)
        with self.assertRaises(CiRedError) as cm:
            pr_ready._ci_note(self.d, {}, BR, checks)
        self.assertIn(self.tip, str(cm.exception))

    def test_merge_gate_red_text_names_the_sha_it_read(self):
        self.use_gh([self.tip], {self.tip: RED})
        with self.assertRaises(BlockedError) as cm:
            pr_checks._checks_wait(self.d, {}, BR, clock=FakeClock)
        self.assertIn(self.tip, str(cm.exception))

    def test_no_local_branch_reads_the_pr_head_once(self):
        gh = self.use_gh([self.old], {})
        self.assertEqual(pr_wait.head_pushed(self.d, "stage/none", 60, FakeClock), self.old)
        self.assertEqual(len([c for c in gh.calls if c.startswith("gh pr view")]), 1)


if __name__ == "__main__":
    unittest.main()
