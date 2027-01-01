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
from pipeline import cli_orch_cmds, cli_retry, worktree, worktree_merge
from tests.support.tmpdirs import tracked_mkdtemp


def sh(repo, *cmd):
    return subprocess.run(["git", "-C", repo, *cmd], check=True, capture_output=True, text=True).stdout.strip()


class RetryDirtyRefuseTest(unittest.TestCase):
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
            json.dump({"repo": "main", "branch_work": "dev"}, f)
        sh(self.m, "init", "-q", "-b", "dev")
        self.put(self.m, "f", "x")
        with open(f"{self.t}/.work/s/task-1.md", "w") as f:
            f.write("Predicted paths: src/x")
        self.info = worktree.create(self.t, "s", "task-1")
        self.addCleanup(worktree_merge.remove, self.t, "s", "task-1", True)
        self.root = self.info["root"]
        self.log = f"{self.t}/.work/s/orch.jsonl"

    def put(self, repo, name, text):
        with open(f"{repo}/{name}", "w") as f:
            f.write(text)
        sh(repo, "add", name)
        sh(repo, "commit", "-qm", name)

    def retry(self, **extra):
        a = types.SimpleNamespace(dir=self.t, stage="s", step="task-1", cmd="retry", pick=[], **extra)
        with contextlib.redirect_stderr(io.StringIO()), unittest.mock.patch.object(cli_retry, "jprint"):
            cli_retry.refresh_job(a, self.log)

    def test_dirty_tracked_refused_without_discard(self):
        self.put(self.m, "backlog", "2")  # the stage moved: a refresh would rebase now
        with open(f"{self.root}/f", "w") as f:
            f.write("mine")
        with self.assertRaises(SystemExit) as cm:
            self.retry()
        self.assertIn("f", str(cm.exception))
        self.assertIn("--discard", str(cm.exception))
        with open(f"{self.root}/f") as f:
            self.assertEqual(f.read(), "mine")  # nothing reset
        self.assertFalse(os.path.exists(f"{self.root}/backlog"))  # nothing rebased

    def test_discard_resets_tracked_edit_and_lists_it(self):
        with open(f"{self.root}/f", "w") as f:
            f.write("mine")
        self.retry(discard=True)
        with open(f"{self.root}/f") as f:
            self.assertEqual(f.read(), "x")
        with open(self.log) as f:
            evs = [json.loads(ln) for ln in f if ln.strip()]
        discarded = [e["discarded"] for e in evs if e.get("ev") == "retry_refresh"]
        self.assertTrue(discarded and any(x.endswith(": M f") for x in discarded[0]))  # "<rel>: M f", exact path

    def test_untracked_only_not_refused(self):
        with open(f"{self.root}/junk", "w") as f:
            f.write("z")
        self.retry()
        self.assertTrue(os.path.isfile(f"{self.root}/junk"))

    def test_refused_retry_with_addendum_leaves_task_file_unchanged(self):
        task = f"{self.t}/.work/s/task-1.md"
        with open(task) as f:
            before = f.read()
        with open(f"{self.root}/f", "w") as f:
            f.write("mine")
        a = types.SimpleNamespace(
            dir=self.t,
            stage="s",
            step="task-1",
            cmd="retry",
            pick=[],
            discard=False,
            addendum="extra text",
            note="",
            note_file="",
            field="",
            value="",
            verify=False,
            from_step="",
        )
        with contextlib.redirect_stderr(io.StringIO()), unittest.mock.patch.object(cli_orch_cmds, "jprint"), self.assertRaises(SystemExit):
            cli_orch_cmds.retry_prepare(a, self.log)
        with open(task) as f:
            self.assertEqual(f.read(), before)  # refused before the addendum write
        with open(f"{self.root}/f") as f:
            self.assertEqual(f.read(), "mine")


if __name__ == "__main__":
    unittest.main()
