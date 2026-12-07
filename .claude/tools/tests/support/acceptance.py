"""Shared fixtures for acceptance tests: a throwaway git repo holding a Plan.md, and a worktree listing."""

import os
import subprocess

from pipeline.configuration import work_branch
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

PLAN = "# Plan: f\n\n## Acceptance checklist\n- cmd: `true` (exit 0)\n- cmd: false\n- eyes: looks right\n\n## Phases\n"


def make_repo(plan):
    d = tracked_mkdtemp(prefix="accept-repo-")
    git(d, "init", "-q")
    with open(os.path.join(d, "f.txt"), "w") as f:
        f.write("x")
    git(d, "add", "f.txt")
    git(d, "commit", "-qm", "init")
    git(d, "branch", work_branch({}, "f"))
    os.makedirs(os.path.join(d, ".work", "f"))
    with open(os.path.join(d, ".work", "f", "Plan.md"), "w") as f:
        f.write(plan)
    return d


def worktrees(d):
    return subprocess.run(["git", "-C", d, "worktree", "list"], check=True, capture_output=True, text=True).stdout.strip().splitlines()
