"""orch retry whose rebase conflicts: the step is recorded BLOCKED with the conflicting files and the resolve command; no retry is written."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, cli_retry, worktree, worktree_merge
from tests.support.tmpdirs import tracked_mkdtemp


def sh(repo, *cmd):
    return subprocess.run(["git", "-C", repo, *cmd], check=True, capture_output=True, text=True).stdout.strip()


class RetryConflictTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "merge_fix_tries": 0}, f)
        sh(self.m, "init", "-q", "-b", "dev")
        self.put(self.m, "f", "x")
        with open(f"{self.t}/.work/s/conflict-step.md", "w") as f:
            f.write("Predicted paths: src/x")
        self.info = worktree.create(self.t, "s", "conflict-step")
        self.addCleanup(worktree_merge.remove, self.t, "s", "conflict-step", True)

    def put(self, repo, name, text):
        with open(f"{repo}/{name}", "w") as f:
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
        with open(f"{self.t}/.work/s/orch.jsonl", encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_conflict_records_blocked(self):
        self.make_conflict()
        msg = self.retry()
        self.assertIn("BLOCKED", msg)
        rep = [e for e in self.log() if e["ev"] == "report"]
        self.assertEqual(len(rep), 1)
        self.assertEqual(rep[0]["verdict"], "BLOCKED")
        self.assertEqual(rep[0]["task"], "conflict-step")
        self.assertIn("conflicts in f", rep[0]["reason"])
        self.assertIn(f"git -C {self.info['root']} rebase", rep[0]["reason"])
        with open(rep[0]["file"], encoding="utf-8") as f:
            self.assertTrue(f.readline().startswith("VERDICT: BLOCKED"))
        self.assertFalse([e for e in self.log() if e["ev"] == "retry"])


CFG = {"branch_work": "stage/{feature}", "branch_release": "master", "repo": ""}
SHARED = ".ruff-baseline/E501.txt"  # a shared list folder (RUFF_BASELINE_DIR): its conflicts resolve by script


class SyncStageCommitFails(unittest.TestCase):
    """orch sync-stage: a shared-list conflict resolves, then the merge commit is refused by a pre-commit hook: the error surfaces, the stage tip does not move."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        os.makedirs(f"{self.t}/.work/s")
        os.makedirs(f"{self.t}/.ruff-baseline")
        sh(self.t, "init", "-q", "-b", "master")
        self.put("a\nb\n", "base")
        sh(self.t, "checkout", "-q", "-b", "stage/s")
        self.put("b\n", "stage deletes a")
        sh(self.t, "checkout", "-q", "master")
        self.put("a\n", "master deletes b")
        hook = f"{self.t}/.git/hooks/pre-commit"
        with open(hook, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\necho 'pre-commit refused the merge' >&2\nexit 1\n")
        os.chmod(hook, 0o755)

    def put(self, text, msg):
        with open(f"{self.t}/{SHARED}", "w", encoding="utf-8") as f:
            f.write(text)
        sh(self.t, "add", SHARED)
        sh(self.t, "commit", "-qm", msg)

    def test_failed_merge_commit_surfaces_and_stage_tip_stays(self):
        tip = sh(self.t, "rev-parse", "stage/s")
        a = argparse.Namespace(cmd="sync-stage", stage="s", name="", dir=self.t)
        with (
            unittest.mock.patch.object(cli_retry, "project", return_value=CFG),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(RuntimeError) as cm,
        ):
            cli_retry.cmd_sync_stage(a)
        self.assertIn("pre-commit refused the merge", str(cm.exception))
        self.assertEqual(sh(self.t, "rev-parse", "stage/s"), tip)
        # the refused commit left the merge in progress (MERGE_HEAD set, nothing committed); the next sync-stage refuses it by name
        merge_head = subprocess.run(["git", "-C", self.t, "rev-parse", "-q", "--verify", "MERGE_HEAD"], check=False, capture_output=True, text=True)
        self.assertEqual(merge_head.returncode, 0)
