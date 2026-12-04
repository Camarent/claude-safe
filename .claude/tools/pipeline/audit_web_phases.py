"""Web and UI audit steps: the UX screenshot step, the UX block check and the end-to-end finding for `flags: ui` stages."""

import os
import re
import shlex

from .configuration import (
    DONE,
    WORK_DIR,
    tool_cmd,
)
from .steps import step
from .task_text import has_e2e_task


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
    stage_root = os.path.join(a.dir, WORK_DIR, a.stage)  # task files sit in .work/<stage>/, next to TASKS.md
    if has_e2e_task(stage_root, tasks, skip_fix=True, skip_ids=skip_ids):
        return None
    return "FAIL: ui stage: no task in any wave has a Done line naming an end-to-end flow against a real server or browser: add a final e2e task"
