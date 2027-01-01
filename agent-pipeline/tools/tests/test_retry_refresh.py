import contextlib
import io
import json
import os
import subprocess
import sys
import types
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, cli_retry, steps, steps_history, worktree, worktree_merge, worktree_refresh
from tests.support.gitrepo import fresh_repo
from tests.support.tmpdirs import tracked_mkdtemp


def sh(repo, *cmd):
    return subprocess.run(["git", "-C", repo, *cmd], check=True, capture_output=True, text=True).stdout.strip()


class RefreshTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "merge_fix_tries": 0}, f)
        fresh_repo(self.m, "dev")
        self.put(self.m, "f", "x")
        with open(f"{self.t}/.work/s/task-1.md", "w") as f:
            f.write("Predicted paths: src/x")
        self.info = worktree.create(self.t, "s", "task-1")
        self.addCleanup(worktree_merge.remove, self.t, "s", "task-1", True)

    def put(self, repo, name, text):
        with open(f"{repo}/{name}", "w") as f:
            f.write(text)
        sh(repo, "add", name)
        sh(repo, "commit", "-qm", name)

    def test_rebases_onto_moved_base(self):
        root = self.info["root"]
        self.put(root, "own", "1")
        self.put(self.m, "backlog", "2")  # a merge landed on the stage branch after dispatch
        res = worktree_refresh.refresh(self.t, "s", "task-1")
        self.assertEqual(res["rebased"], ["main"])
        self.assertTrue(os.path.isfile(f"{root}/backlog") and os.path.isfile(f"{root}/own"))

    def test_conflict_aborts(self):
        root = self.info["root"]
        self.put(root, "f", "mine")
        self.put(self.m, "f", "theirs")
        with self.assertRaisesRegex(RuntimeError, "conflicts"):
            worktree_refresh.refresh(self.t, "s", "task-1")
        self.assertEqual(sh(root, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(sh(root, "rev-parse", "--path-format=absolute", "--git-path", "rebase-merge")))

    def test_discard_dirty_when_blocked(self):
        root = self.info["root"]
        with open(f"{root}/junk", "w") as f:
            f.write("z")
        with open(f"{root}/f", "w") as f:
            f.write("changed")
        worktree_refresh.refresh(self.t, "s", "task-1")  # not blocked: kept
        self.assertTrue(os.path.isfile(f"{root}/junk"))
        res = worktree_refresh.refresh(self.t, "s", "task-1", discard=True)
        self.assertEqual(len(res["discarded"]), 1)  # the tracked edit only: the untracked junk is the dev's file and stays
        self.assertEqual(sh(root, "status", "--porcelain"), "?? junk")

    def test_retry_refreshes_before_dev(self):
        root = self.info["root"]
        self.put(root, "own", "1")
        self.put(self.m, "backlog", "2")  # stage moved after dispatch
        with open(f"{root}/f", "w") as f:  # leftover of the dead dev
            f.write("changed")
        a = types.SimpleNamespace(dir=self.t, stage="s", step="task-1", cmd="retry", note="", addendum="", from_step="", verify=False, discard=True)
        order = []
        real_refresh, real_append = worktree_refresh.refresh, cli_orch.append_event

        def refresh(*args, **kw):
            order.append(("refresh", kw.get("discard")))
            return real_refresh(*args, **kw)

        def append(log, ev):
            order.append(("event", ev["ev"]))
            return real_append(log, ev)

        with (
            unittest.mock.patch.object(worktree_refresh, "refresh", side_effect=refresh),
            unittest.mock.patch.object(cli_orch, "append_event", side_effect=append),
            unittest.mock.patch.object(cli_retry, "append_event", side_effect=append),
            unittest.mock.patch.object(cli_orch, "jprint"),
            unittest.mock.patch.object(cli_retry, "jprint"),
        ):
            cli_orch.cmd_reset(a)  # the retry path: refresh, then the retry event the driver dispatches on
        self.assertIn(("refresh", True), order)
        self.assertLess(order.index(("refresh", True)), order.index(("event", "retry")))
        self.assertTrue(os.path.isfile(f"{root}/backlog") and os.path.isfile(f"{root}/own"))
        self.assertEqual(sh(root, "status", "--porcelain"), "")

    def test_review_retry_keeps_refresh_out_of_last_event(self):
        # retry --from review: the rebase record is written before the marker, and the driver's next step reads the log after it
        root = self.info["root"]
        self.put(root, "own", "1")
        self.put(self.m, "backlog", "2")  # stage moved after dispatch
        a = types.SimpleNamespace(dir=self.t, stage="s", step="task-1", cmd="retry", note="", addendum="", from_step="review", verify=False)
        log = cli_orch.paths(a)[1]
        cli_orch.append_event(
            log, {"ev": "dispatch", "task": "task-1", "id": "a1", "agent": "dev", "role": "dev", "model": "haiku", "why": None, "free": False}
        )
        cli_orch.append_event(log, {"ev": "report", "task": "task-1", "id": "a1", "role": "dev", "verdict": "DONE", "file": "d.md"})
        with unittest.mock.patch.object(cli_orch, "jprint"):
            cli_orch.cmd_reset(a)
        evs = cli_orch.read_jsonl(log)
        self.assertEqual(evs[-1]["ev"], "retry")
        mine = steps_history.history(evs, "task-1")
        self.assertEqual((mine[-1]["ev"], mine[-1]["verdict"]), ("report", "DONE"))
        decision = steps.next_step(
            types.SimpleNamespace(stage="s", dir=self.t, orch_events=mine), {"id": "task-1", "owner_sonnet": False, "review_sonnet": False}, mine, "a9"
        )
        self.assertIsNotNone(decision)

    def test_moved_stage_clean_pick_rebuilds_in_same_call(self):
        # the rebase is made to fail (a hang, say) while the job's own commit re-applies cleanly on the moved stage
        root = self.info["root"]
        self.put(root, "own", "1")
        self.put(self.m, "backlog", "2")  # stage moved after dispatch
        own = sh(root, "rev-parse", "HEAD")
        a = types.SimpleNamespace(dir=self.t, stage="s", step="task-1", cmd="retry", note="", addendum="", from_step="", verify=False)

        def rebase_fails(path, rel, base, branch):
            raise worktree_refresh.RefreshConflictError("rebase hangs", [], path, base, worktree_refresh._own_commits(path, base))

        with (
            unittest.mock.patch.object(worktree_refresh, "_rebase_job", side_effect=rebase_fails),
            unittest.mock.patch.object(cli_orch, "jprint"),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cli_orch.cmd_reset(a)  # no SystemExit: the retry continues in this call, no second retry needed
        evs = cli_orch.read_jsonl(cli_orch.paths(a)[1])
        self.assertEqual([e["ev"] for e in evs if e["ev"] in ("report", "retry")], ["retry"])
        self.assertEqual([e["picked"] for e in evs if e["ev"] == "retry_refresh"], [[own]])  # the job's own commit, re-applied on the moved stage
        self.assertNotEqual(sh(root, "rev-parse", "HEAD"), own)
        self.assertTrue(os.path.isfile(f"{root}/backlog") and os.path.isfile(f"{root}/own"))
        self.assertEqual(sh(root, "status", "--porcelain"), "")

    def test_moved_stage_conflicting_pick_stops_blocked_tip_unchanged(self):
        root = self.info["root"]
        self.put(root, "f", "mine")
        self.put(self.m, "f", "theirs")  # the rebase conflicts, and so does the re-apply of "mine"
        tip = sh(root, "rev-parse", "HEAD")
        a = types.SimpleNamespace(dir=self.t, stage="s", step="task-1", cmd="retry", note="", addendum="", from_step="", verify=False)
        with (
            unittest.mock.patch.object(cli_orch, "jprint"),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as cm,
        ):
            cli_orch.cmd_reset(a)
        self.assertIn("BLOCKED", str(cm.exception))
        self.assertEqual(sh(root, "rev-parse", "HEAD"), tip)  # the branch tip is restored: no own commit lost
        self.assertEqual(sh(root, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(sh(root, "rev-parse", "--path-format=absolute", "--git-path", "CHERRY_PICK_HEAD")))
        evs = cli_orch.read_jsonl(cli_orch.paths(a)[1])
        reason = [e for e in evs if e["ev"] == "report"][-1]["reason"]
        self.assertIn("conflicts in f", reason)
        self.assertIn(f"rebuild: git -C {root} cherry-pick {tip}", reason)
        self.assertFalse([e for e in evs if e["ev"] == "retry"])


if __name__ == "__main__":
    unittest.main()
