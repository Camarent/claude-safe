"""The merge re-checks the exact head: checks and PR alerts must pass on the sha the merge is pinned to (--match-head-commit); no force option exists."""

import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checks, pr_findings, pr_ops

CFG = {"ci_available": True}
TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GREEN = subprocess.CompletedProcess(["gh"], 0, "", "")
RED = subprocess.CompletedProcess(["gh"], 1, "ci", "")
HEAD = "abc123"


def alert():
    return pr_findings.Alert(kind="code", number=1, rule="py/sql", severity="high", path="a.py", line=3, message="m", help="h", url="https://x/new")


class MergeRecheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        self.enter(mock.patch.object(pr_base, "_view", side_effect=self.view))
        self.enter(mock.patch.object(pr_base, "_run", side_effect=self.fake_run))
        self.enter(mock.patch.object(pr_base, "_merge_title", return_value="title"))
        self.enter(mock.patch.object(pr_ops, "_has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "_has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "_pr_checks", return_value=GREEN))
        self.enter(mock.patch.object(pr_checks, "_failing", return_value=["ci"]))
        self.enter(mock.patch.object(pr_findings, "pr_alerts", return_value={"new": [], "old": []}))

    def enter(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def view(self, repo, br, field):
        values = {"state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "number": 7, "baseRefName": "master", "createdAt": "2026-01-01T00:00:00Z"}
        if field == "headRefOid":
            return HEAD
        return values[field]

    def fake_run(self, args, repo, *rest):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    def merges(self):
        return [c for c in self.calls if c[:3] == ["gh", "pr", "merge"]]

    def merge(self, cfg=CFG):
        return pr_ops._merge(self.tmp.name, self.tmp.name, cfg, "s", "b")

    def test_clean_head_merges_pinned_to_the_rechecked_sha(self):
        self.merge()
        self.assertEqual(len(self.merges()), 1)
        args = self.merges()[0]
        self.assertEqual(args[args.index("--match-head-commit") + 1], HEAD)

    def test_red_checks_at_merge_block_without_merge(self):
        with mock.patch.object(pr_checks, "_pr_checks", return_value=RED), self.assertRaises(pr_base.Blocked):
            self.merge()
        self.assertEqual(self.merges(), [])

    def test_new_alert_at_merge_blocks_without_merge(self):
        with (
            mock.patch.object(pr_findings, "pr_alerts", return_value={"new": [alert()], "old": []}),
            self.assertRaises(pr_base.Blocked) as cm,
        ):
            self.merge()
        self.assertNotIsInstance(cm.exception, pr_ops.FindingsFound)
        self.assertEqual(self.merges(), [])

    def test_ci_off_skips_checks_and_alerts(self):
        with (
            mock.patch.object(pr_findings, "pr_alerts", side_effect=AssertionError("must not be called")),
            mock.patch.object(pr_checks, "_pr_checks", side_effect=AssertionError("must not be called")),
        ):
            self.merge({"ci_available": False})
        self.assertEqual(len(self.merges()), 1)

    def test_no_force_merge_or_admin_option(self):
        for path in (os.path.join(TOOLS, "pr_steps.py"), *(os.path.join(TOOLS, "pipeline", m) for m in ("pr_ops.py", "pr_checks.py", "pr_land.py"))):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("--force-merge", text, path)
            self.assertNotIn("--admin", text, path)


if __name__ == "__main__":
    unittest.main()
