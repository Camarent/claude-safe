"""The stuck reminder's merge check: a branch merged by hand, or by a merged pull request, sends no reminder for its leftover BLOCKED.md."""

import json
import subprocess
import sys
import unittest
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import pr_mode, pr_ops
from pipeline.backlog_merged import stage_merged
from pipeline.backlog_state import LoopState
from pipeline.configuration import BLOCKED_FILE, WORK_DIR
from pipeline.stuck_reminder import StuckPorts, remind
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "feat"
START = datetime(2026, 12, 25, tzinfo=UTC)
HOURS = 8


def _at(hours: int) -> datetime:
    return START + timedelta(hours=hours)


class StageMergedTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tracked_mkdtemp()) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "tester")
        self.git("config", "user.email", "tester@example.com")
        (self.repo / ".git" / "info" / "exclude").write_text(f"{WORK_DIR}/\n")
        (self.repo / "pipeline.json").write_text(json.dumps({"branch_release": "main"}))
        self.commit("a.txt", "1")
        self.git("switch", "-q", "-c", f"stage/{STAGE}")
        self.sent: list[str] = []

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def commit(self, name, text):
        (self.repo / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def remind_after_limit(self, merged):
        folder = self.repo / WORK_DIR / STAGE
        folder.mkdir(parents=True, exist_ok=True)
        (folder / BLOCKED_FILE).write_text("blocked\n")
        for hours in (0, HOURS):
            ports = StuckPorts(now=partial(_at, hours), send=lambda text: self.sent.append(text) is None, driver_live=lambda _f: False, merged=merged)
            remind(LoopState(self.repo), [self.repo], ports, HOURS)

    def real_check(self, folder, stage):
        return stage_merged(folder, stage, {})

    def test_hand_squash_merge_with_a_leftover_block_file_sends_nothing(self):
        self.commit("b.txt", "work")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--squash", f"stage/{STAGE}")
        self.git("commit", "-q", "-m", "by hand")
        self.remind_after_limit(self.real_check)
        self.assertEqual(self.sent, [])

    def test_a_merge_commit_by_hand_counts_and_a_fast_forward_does_not(self):
        self.commit("b.txt", "work")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--ff-only", f"stage/{STAGE}")
        self.assertFalse(stage_merged(self.repo, STAGE, {}))  # looks like a fresh branch
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.git("merge", "-q", "--no-ff", "-m", "by hand", f"stage/{STAGE}")
        self.commit("c.txt", "later work on main")
        self.git("branch", "stage/fresh")
        self.assertFalse(stage_merged(self.repo, "fresh", {}))
        self.assertTrue(stage_merged(self.repo, STAGE, {}))

    def test_unmerged_fresh_and_missing_branches_still_remind(self):
        self.assertFalse(stage_merged(self.repo, STAGE, {}))  # no commit of its own yet
        self.assertFalse(stage_merged(self.repo, "never-made", {}))
        self.commit("b.txt", "work")
        self.remind_after_limit(self.real_check)
        self.assertEqual(len(self.sent), 1)

    def test_a_merge_check_that_raises_still_reminds(self):
        def broken(_folder, _stage):
            raise RuntimeError("git is gone")

        with self.assertLogs("pipeline.stuck_reminder", level="ERROR"):
            self.remind_after_limit(broken)
        self.assertEqual(len(self.sent), 1)

    def test_merged_pull_request_counts_and_the_gh_call_gets_the_loop_token(self):
        self.commit("b.txt", "work")
        with (
            mock.patch.object(pr_mode, "gh_needed", return_value=True),
            mock.patch.object(pr_ops, "stage_pr_merged", autospec=True, return_value=True) as asked,
        ):
            self.assertTrue(stage_merged(self.repo, f"{STAGE}/phases/01-a", {"GH_TOKEN": "t"}))
        self.assertEqual(asked.call_args.args[1], f"stage/{STAGE}")
        self.assertEqual(asked.call_args.kwargs["env"]["GH_TOKEN"], "t")


if __name__ == "__main__":
    unittest.main()
