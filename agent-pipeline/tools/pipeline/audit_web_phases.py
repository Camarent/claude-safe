"""Web and UI audit steps: the UX screenshot step, the UX block check and the end-to-end finding for `flags: ui` stages."""

import os
import re
import shlex

from . import plan_files as pf
from .configuration import (
    DONE,
    PHASES_DIR,
    SKIPPED,
    UX_SKIP_STEP,
    WORK_DIR,
    tool_cmd,
)
from .steps_phase import step
from .task_text import has_e2e_task
from .util import read_text


def _task_sets(a, tasks) -> list[tuple[str, list[dict]]]:
    """-> (stage_dir, entries) groups the e2e check reads: the stage's own tasks, and for a feature phase (stage `FEATURE/phases/NN`) the tasks of every other phase folder of the feature."""
    feature, sep, _ = a.stage.partition(f"/{PHASES_DIR}/")
    own_dir = os.path.join(a.dir, WORK_DIR, a.stage)
    groups = [(own_dir, tasks)]
    if not sep:
        return groups
    root = os.path.join(a.dir, WORK_DIR, feature, PHASES_DIR)
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        folder = os.path.join(root, name)
        if folder != own_dir:
            groups.append((folder, pf.read_entries(folder)))
    return groups


def ux_shots_step(a, audit_dir, sid, why):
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


def ux_skip_step(a) -> dict:
    """The script step that records the ux review as skipped (UNVERIFIED-WEB, no model) on a ui stage whose AUDIT.md has no ux block."""
    return step(
        UX_SKIP_STEP,
        "script",
        None,
        f"{tool_cmd('ops_steps.py')} uxskip --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage}",
        {SKIPPED},
        None,
        "ui stage with no ux block in AUDIT.md: the ux review is recorded as skipped (UNVERIFIED-WEB), not run",
    )


def has_ux_block(flags, audit_md) -> bool:
    """UX review is project specific: no UI flag or no `ux` block in AUDIT.md, no UX review."""
    return bool(flags["ui"] and re.search(r"^```ux\s*$", audit_md, re.M))


def ui_e2e_finding(a, flags, tasks) -> str | None:
    """-> a FAIL finding when a `flags: ui` stage has no task whose Done names an end-to-end flow (E2E_DONE_RE, the helper plan_check also uses). A task with the `Audit-fix: yes` header never counts. None otherwise."""
    if not flags["ui"] or not tasks:
        return None
    # task files sit in .work/<stage>/, next to TASKS.md; a feature phase also counts the other phase folders
    if any(has_e2e_task(d, ents, skip_fix=True) for d, ents in _task_sets(a, tasks)):
        return None
    return "FAIL: ui stage: no task has a Done line naming an end-to-end flow against a real server or browser: add a final e2e task"


def reshoot(a, cfg, flags, audit_dir, suffix):
    """Fresh screenshots after the fixes of a ux audit, before its re-audit SUFFIX."""
    # The ux-shots step needs a ux block in AUDIT.md: without one, ux_run.py has no flow to shoot and stops the stage.
    audit_md = read_text(os.path.join(audit_dir, cfg["audit_file"]))
    if has_ux_block(flags, audit_md):
        yield [ux_shots_step(a, audit_dir, f"ux-shots{suffix}", "after the fixes: fresh screenshots for the ux re-check")]
