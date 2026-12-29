"""orch retry whose job rebase conflicts and whose rebuild on the stage tip conflicts too: the step is recorded BLOCKED with the conflicting files and the rebuild commands, and no dev is dispatched (no dispatch event, no retry event)."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, worktree, worktree_merge
from tests.support.tmpdirs import tracked_mkdtemp

TASKS = (
    "| task | what | owner | price | review |\n|---|---|---|---|---|\n| conflict-step | a | dev | 1 | wave 1, haiku |\n\n"
    "## Graph\nwave 1: conflict-step\nflags: no-merge no-test no-audit no-retro\n"
)


def sh(repo, *cmd):
    return subprocess.run(["git", "-C", repo, *cmd], check=True, capture_output=True, text=True).stdout.strip()


class RetryConflictNoDevTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = os.path.join(self.t, "main")
        os.makedirs(self.m)
        os.makedirs(os.path.join(self.t, ".work", "s"))
        with open(os.path.join(self.t, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({"repo": "main", "branch_work": "dev", "merge_fix_tries": 0}, f)
        sh(self.m, "init", "-q", "-b", "dev")
        self.put(self.m, "f", "x")
        with open(os.path.join(self.t, ".work", "s", "conflict-step.md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: f")
        self.info = worktree.create(self.t, "s", "conflict-step")
        self.addCleanup(worktree_merge.remove, self.t, "s", "conflict-step", True)

    def put(self, repo, name, text):
        with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
            f.write(text)
        sh(repo, "add", name)
        sh(repo, "commit", "-qm", name)

    def make_conflict(self):
        self.put(self.info["root"], "f", "mine")
        self.put(self.m, "f", "theirs")

    def retry(self):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step="conflict-step", note="", from_step="", addendum="")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            cli_orch.cmd_reset(a)
        return str(cm.exception)

    def log(self):
        with open(os.path.join(self.t, ".work", "s", "orch.jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_conflict_blocks_with_files_and_rebuild_command(self):
        self.make_conflict()
        msg = self.retry()
        root = self.info["root"]
        self.assertIn("BLOCKED", msg)
        self.assertIn("conflicts in f;", msg)
        self.assertIn(f"rebuild: git -C {root} reset --hard {self.info['base']}", msg)
        self.assertIn(f"rebuild: git -C {root} cherry-pick ", msg)
        reps = [e for e in self.log() if e["ev"] == "report"]
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["verdict"], "BLOCKED")
        self.assertEqual(reps[0]["role"], "dev")
        self.assertIn("f", reps[0]["reason"])

    def next_action(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli_orch.main(["next", "--stage", "s", "--dir", self.t])
        return json.loads(out.getvalue())

    def test_conflict_dispatches_no_dev(self):
        with open(os.path.join(self.t, ".work", "s", "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(TASKS)
        self.make_conflict()
        self.retry()
        act = self.next_action()
        evs = self.log()
        self.assertNotEqual(act["action"], "dispatch", act)
        self.assertFalse([e for e in evs if e["ev"] == "retry"])
        self.assertFalse([e for e in evs if e["ev"] == "dispatch"])


if __name__ == "__main__":
    unittest.main()
