"""`nonrepo:` error: a code task whose Predicted paths name no path inside the repo, so the dev has no file of the repo to edit."""

import os

from .plan_files import paths_in, task_type
from .util import read_text

NONREPO_PREFIX = "nonrepo:"  # error prefix of plan_nonrepo.check


def _is_repo_path(path):
    return not os.path.isabs(path) and ".." not in path.split("/")


def check(d, tid) -> list[str]:
    """-> [a `nonrepo:` problem] for task TID of repo D when its Type is code (the default) and no Predicted path is a relative path inside the repo. Report, research and ops tasks have no code to edit: they pass."""
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "code" or any(_is_repo_path(p) for p in paths_in(text)):
        return []
    return [f"{NONREPO_PREFIX} {tid}: code task names no repo path in Predicted paths: move the work to an ops step or the request file"]
