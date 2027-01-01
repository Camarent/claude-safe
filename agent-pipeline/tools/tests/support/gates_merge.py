"""Shared base for the `gates_merge` and `gates_final` tests: a throwaway stage repo with a merge gate and job worktrees."""

import json
import os
import sys
import unittest
import unittest.mock
from typing import Any

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, TOOLS)
from pipeline import worktree, worktree_merge
from pipeline.configuration import MERGE_GATES_KEY
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

SLOW = {"name": "slow", "cmd": "echo hit >> {marker}"}


class Base(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        self.marker = f"{self.t}/hits"
        self.cfg: dict[str, Any] = {
            "repo": "main",
            "branch_work": "dev",
            "worktrees": True,
            "gates": [{"name": "t", "cmd": "true"}],
            MERGE_GATES_KEY: [{**SLOW, "cmd": SLOW["cmd"].format(marker=self.marker)}],
        }
        self.write_cfg()
        git(self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        git(self.m, "add", "f")
        git(self.m, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/task-1.md", "w") as f:
            f.write("Predicted paths: src/x")

    def write_cfg(self):
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump(self.cfg, f)

    def job(self, task="task-1", name="a"):
        r = worktree.create(self.t, "s", task)
        with open(f"{r['root']}/{name}", "w") as f:
            f.write(task)
        worktree_merge.commit(self.t, "s", task, f"feat(x): add {name}")

    def hits(self):
        return len(open(self.marker).read().splitlines()) if os.path.exists(self.marker) else 0
