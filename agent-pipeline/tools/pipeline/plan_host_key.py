"""Plan-time warning for plan_check: a task that edits the release host template (`release.host_template`, a glob) has no line
that says how a new key reaches a kept host config. A warning only (never fails a check); no glob means silent."""

import fnmatch
import os

from . import task_text
from .configuration import project
from .configuration.release import RELEASE_HOST_TEMPLATE, release_entries
from .plan_files import task_paths
from .util import read_text

DEPLOY_FIELD = "Deploy"  # the task-file line that says how a new required key reaches a kept host config
HOST_KEY_PREFIX = "host-key: "  # warning prefix: a release host template is edited with no Deploy line


def host_key_warnings(d, ents, workspace) -> list[str]:
    """-> one `host-key:` warning per task of the stage in D (entries ENTS) whose Predicted paths match the
    release host template of WORKSPACE and that has no Deploy line."""
    entries = release_entries(project(workspace))
    pattern = entries[RELEASE_HOST_TEMPLATE] if entries else ""
    if not pattern:
        return []
    out: list[str] = []
    for tid in (e["id"] for e in ents):
        matched = [p for p in task_paths(d, tid) if fnmatch.fnmatchcase(p, pattern)]
        if not matched or any(value.strip() for _, value in task_text.lines(read_text(os.path.join(d, tid + ".md")), DEPLOY_FIELD)):
            continue
        out.append(
            f"{HOST_KEY_PREFIX}{tid}: {matched[0]} is a release host template ({pattern}): "
            "a new required key reaches a kept host config only at release time: "
            "add a Deploy line saying how it reaches the kept host config"
        )
    return out
