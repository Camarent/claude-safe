"""`nonrepo:` error: a code task whose Predicted paths name no path inside the repo, so the dev has no file of the repo to edit."""

import os

from .configuration import WORK_DIR
from .plan_files import paths_in, task_type
from .util import read_text

NONREPO_PREFIX = "nonrepo:"  # error prefix of plan_nonrepo.check


def _in_work_dir(path):
    return os.path.normpath(path).split(os.sep)[0] == WORK_DIR


def _is_repo_path(path):
    return not os.path.isabs(path) and ".." not in path.split("/") and not _in_work_dir(path)


def check(d, tid) -> list[str]:
    """-> [a `nonrepo:` problem] for task TID of repo D when its Type is code (the default) and no Predicted path is a relative path inside the repo.
    A path under WORK_DIR (a plan or task file) is not in the job worktree, so it can give no diff. Report, research and ops tasks have no code to edit: they pass."""
    text = read_text(os.path.join(d, tid + ".md"))
    paths = paths_in(text)
    if task_type(text) != "code" or any(_is_repo_path(p) for p in paths):
        return []
    if any(_in_work_dir(p) for p in paths):
        why = "a job has no diff for them; amend the plan yourself (cs-plan) and drop the task"
        return [f"{NONREPO_PREFIX} {tid}: only {WORK_DIR}/ files in Predicted paths: {why}"]
    return [f"{NONREPO_PREFIX} {tid}: code task names no repo path in Predicted paths: move the work to an ops step or the request file"]
