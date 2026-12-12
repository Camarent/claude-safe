"""Web and UI audit steps: the UX screenshot step, the UX block check and the end-to-end finding for `flags: ui` stages."""

import os
import re
import shlex

from . import plan_files as pf
from .configuration import (
    DONE,
    PHASES_DIR,
    WORK_DIR,
    tool_cmd,
)
from .steps import step
from .task_text import has_e2e_task


def _task_sets(a, tasks) -> list[tuple[str, list[dict], bool]]:
    """-> (stage_dir, entries, own) groups the e2e check reads: the stage's own tasks, and for a feature phase (stage `FEATURE/phases/NN`) the tasks of every other phase folder of the feature. OWN marks the stage's own group."""
    feature, sep, _ = a.stage.partition(f"/{PHASES_DIR}/")
    own_dir = os.path.join(a.dir, WORK_DIR, a.stage)
    groups = [(own_dir, tasks, True)]
    if not sep:
        return groups
    root = os.path.join(a.dir, WORK_DIR, feature, PHASES_DIR)
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        folder = os.path.join(root, name)
        if folder != own_dir:
            groups.append((folder, pf.read_entries(folder), False))
    return groups


def _ux_shots_step(a, audit_dir, sid, why):
    """build, serve, screenshots + layout numbers; no model"""
    return step(
        sid,
        "script",
        None,
        f"{tool_cmd('ux_run.py')} --stage {a.stage} --dir {shlex.quote(a.dir)} --repo {shlex.quote(audit_dir)} --out .work/{a.stage}/{sid}",
        {DONE},
        None,
        why,
    )  # build, serve, screenshots + layout numbers; no model


def _has_ux_block(flags, audit_md) -> bool:
    """UX review is project specific: no UI flag or no `ux` block in AUDIT.md, no UX review."""
    return bool(flags["ui"] and re.search(r"^```ux\s*$", audit_md, re.M))


def ui_e2e_finding(a, flags, tasks, skip_ids=()) -> str | None:
    """-> a FAIL finding when a `flags: ui` stage has no task in any wave whose Done names an end-to-end flow (E2E_DONE_RE, the helper plan_check also uses). SKIP_IDS are the recorded audit fix task ids, never counted. None otherwise."""
    if not flags["ui"] or not tasks:
        return None
    # task files sit in .work/<stage>/, next to TASKS.md; a feature phase also counts the other phase folders
    if any(has_e2e_task(d, ents, skip_fix=True, skip_ids=skip_ids if own else ()) for d, ents, own in _task_sets(a, tasks)):
        return None
    return "FAIL: ui stage: no task in any wave has a Done line naming an end-to-end flow against a real server or browser: add a final e2e task"
