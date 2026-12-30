"""The merge check of the stuck reminder: is the branch of a blocked stage already in the release branch, by a hand merge or a merged pull request."""

import os
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

from . import pr_mode, pr_ops
from .backlog_git import BacklogGit
from .configuration import GIT_SAFE_ENV, project, repo_path, work_branch
from .entry import PHASES_SEP


def never_merged(folder: Path, stage: str) -> bool:
    """The harmless merge check: no stage is merged, so a reminder is never held back by one."""
    return False


def stage_merged(folder: Path, stage: str, gh_env: Mapping[str, str]) -> bool:
    """-> True when the work branch of STAGE (a feature, or a phase of it) in FOLDER is merged: the release branch holds the branch's own commits,
    or the newest pull request of the branch is merged at the branch tip. GH_ENV is added to the environment of the gh call.
    A branch with no commit of its own proves nothing: False, so the reminder still goes out."""
    cfg = project(folder)
    repo = repo_path(str(folder))
    work = work_branch(cfg, stage.partition(PHASES_SEP)[0])
    if BacklogGit(repo, cfg["branch_release"]).is_merged(work):
        return True
    return pr_mode.gh_needed(SimpleNamespace(dir=str(folder))) and pr_ops.stage_pr_merged(repo, work, env={**os.environ, **GIT_SAFE_ENV, **gh_env})
