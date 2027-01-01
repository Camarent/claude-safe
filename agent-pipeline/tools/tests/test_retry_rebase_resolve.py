"""retry on a rebase conflict: the merger resolves it before the dev; when it cannot, the lead is asked."""

import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import cli_orch, cli_retry, graph_batch, rebase_fix, steps, steps_history, worktree, worktree_merge

TASK = {"id": "task-1", "owner_sonnet": False, "review_sonnet": False}


def sh(repo, *cmd):
    return subprocess.run(["git", "-C", repo, *cmd], check=True, capture_output=True, text=True).stdout.strip()


class RetryRebaseResolveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = tmp.name
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True}, f)
        sh(self.m, "init", "-q", "-b", "dev")
        self.commit(self.m, "f", "x")
        with open(f"{self.t}/.work/s/task-1.md", "w") as f:
            f.write("Predicted paths: f")
        self.root = worktree.create(self.t, "s", "task-1")["root"]
        self.addCleanup(worktree_merge.remove, self.t, "s", "task-1", True)
        self.commit(self.root, "f", "mine")
        self.commit(self.m, "f", "theirs")
        self.a = types.SimpleNamespace(dir=self.t, stage="s", step="task-1", cmd="retry", note="", addendum="", from_step="", verify=False)
        self.log = cli_orch.paths(self.a)[1]
        with unittest.mock.patch.object(cli_orch, "jprint"), unittest.mock.patch.object(cli_retry, "jprint"):
            cli_orch.cmd_reset(self.a)

    def commit(self, repo, name, text):
        with open(f"{repo}/{name}", "w") as f:
            f.write(text)
        sh(repo, "add", name)
        sh(repo, "commit", "-qm", text)

    def next_step(self):
        evs = cli_orch.read_jsonl(self.log)
        a = types.SimpleNamespace(dir=self.t, stage="s", orch_events=evs)
        return steps.next_step(a, TASK, steps_history.history(evs, "task-1"), "a1")

    def merger_ran(self, verdict):
        d = self.next_step()
        cli_orch.append_event(self.log, {"ev": "dispatch", "task": d["task"], "id": d["id"], "agent": "merger", "role": "merger"})
        cli_orch.append_event(self.log, {"ev": "report", "task": d["task"], "id": d["id"], "role": "merger", "verdict": verdict, "file": "r.md"})

    def test_conflict_dispatches_the_merger(self):
        d = self.next_step()
        self.assertEqual((d["agent"], d["task"]), ("merger", "merge-fix-task-1"))
        self.assertIn(f"git -C {self.root} rebase", d["prompt"])

    def test_resolved_conflict_goes_on_to_the_dev(self):
        sh(self.root, "rebase", "-q", "-X", "theirs", "dev")  # what the merger does
        self.merger_ran("DONE")
        self.assertEqual(self.next_step()["agent"], "dev")

    def test_blocked_merger_asks_the_lead(self):
        self.merger_ran("BLOCKED")
        r = self.next_step()
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("git rebase --continue", r["message"])

    def test_done_without_a_rebase_gets_a_second_round_then_asks(self):
        self.merger_ran("DONE")
        self.assertEqual(self.next_step()["task"], "merge-fix-task-1-2")
        self.merger_ran("DONE")
        self.assertEqual(self.next_step()["action"], "ask_main")

    def test_reset_leaves_the_rounds_of_task_10_alone(self):
        for sid in ("merge-fix-task-1-2", "merge-fix-task-10"):
            cli_orch.append_event(self.log, {"ev": "dispatch", "task": sid, "id": sid})
        rebase_fix.reset(self.log, "task-1")
        reset = [e["task"] for e in cli_orch.read_jsonl(self.log) if e["ev"] == "retry" and e["task"].startswith("merge-fix")]
        self.assertEqual(reset, ["merge-fix-task-1-2"])

    def test_dropped_job_commit_asks_the_lead(self):
        sh(self.root, "reset", "-q", "--hard", "dev")  # as `rebase --skip` would leave it
        self.merger_ran("DONE")
        r = self.next_step()
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("lacks its commit(s) mine", r["message"])

    def leave_mid_rebase(self):
        with self.assertRaises(subprocess.CalledProcessError):
            sh(self.root, "rebase", "dev")

    def test_merger_ending_mid_rebase_is_aborted(self):
        self.merger_ran("BLOCKED")
        self.leave_mid_rebase()
        self.next_step()
        self.assertEqual(sh(self.root, "status", "--porcelain"), "")
        self.assertTrue(sh(self.root, "symbolic-ref", "HEAD"))

    def test_running_merger_keeps_its_rebase(self):
        d = self.next_step()
        assert d is not None
        cli_orch.append_event(self.log, {"ev": "dispatch", "task": d["task"], "id": d["id"], "agent": "merger", "role": "merger"})
        self.leave_mid_rebase()
        evs = cli_orch.read_jsonl(self.log)
        a = types.SimpleNamespace(dir=self.t, stage="s", orch_events=evs, in_flight=frozenset({d["id"]}))
        r = steps.next_step(a, TASK, [], "a2")
        assert r is not None
        self.assertEqual(r["action"], "wait")
        self.assertIn("UU f", sh(self.root, "status", "--porcelain"))
        self.assertEqual(graph_batch.running_task_steps(evs, [TASK], {d["id"]}), 1)

    def test_retry_aborts_a_leftover_rebase(self):
        self.leave_mid_rebase()
        with unittest.mock.patch.object(cli_orch, "jprint"), unittest.mock.patch.object(cli_retry, "jprint"):
            cli_orch.cmd_reset(self.a)  # no "uncommitted edits" refusal
        self.assertEqual(sh(self.root, "status", "--porcelain"), "")

    def test_skipped_task_dispatches_no_merger(self):
        cli_orch.append_event(self.log, {"ev": "skip", "task": "task-1"})
        self.assertIsNone(self.next_step())


if __name__ == "__main__":
    unittest.main()
