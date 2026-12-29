"""retry on a rebase conflict: the merger resolves it before the dev; when it cannot, the lead is asked."""

import json
import os
import tempfile
import types
import unittest
import unittest.mock

from pipeline import cli_orch, cli_retry, steps, steps_history, worktree, worktree_merge
from tests.test_retry_refresh import sh

TASK = {"id": "task-1", "owner_sonnet": False, "review_sonnet": False}


class RetryRebaseResolveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = tmp.name
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.json", "w") as f:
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


if __name__ == "__main__":
    unittest.main()
