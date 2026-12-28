"""Web and UI audit steps: the UX screenshot step, the UX block check and the end-to-end finding for `flags: ui` stages."""

import fnmatch
import os
import re
import shlex

from . import plan_files as pf
from .configuration import (
    DONE,
    PHASES_DIR,
    SKIPPED,
    UI_SHARED_STYLE_GLOBS,
    UI_SHOTS_CMD_KEY,
    UI_SHOTS_DIR_DEFAULT,
    UI_SHOTS_DIR_KEY,
    UX_SKIP_STEP,
    WORK_DIR,
    is_ui_path,
    tool_cmd,
)
from .steps_phase import step
from .task_text import has_e2e_task

UI_SHOTS_FLAG = "ui_shots"  # audit flags key: the ui_shots_info of the stage, None when no screenshot step runs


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


def ui_shots_round_folder(stage, suffix, cfg) -> str:
    """-> the screenshot folder of an audit round: the `ui_shots_dir` setting, else ui-shots in the stage work folder, plus the
    round suffix (`""` in round 1, `-2` on a re-audit)."""
    folder = cfg.get(UI_SHOTS_DIR_KEY) or os.path.join(WORK_DIR, stage, UI_SHOTS_DIR_DEFAULT)
    return os.path.normpath(folder) + suffix


def ui_shots_step(a, audit_dir, why, sid=UI_SHOTS_DIR_DEFAULT, out=None) -> dict:
    """The script step that takes the screenshots of the changed UI (ui_shots.py, `ui_shots_cmd`) in the audit repo, no model.
    `out` is the picture folder (`--out`); None keeps the folder of the `ui_shots_dir` setting or the default."""
    cmd = f"{tool_cmd('ui_shots.py')} --stage {a.stage} --dir {shlex.quote(a.dir)} --repo {shlex.quote(audit_dir)}"
    if out:
        cmd += f" --out {shlex.quote(out)}"
    return step(sid, "script", None, cmd, {DONE}, None, why)


def ui_shots_info(a, cfg, changed, has_ux) -> dict | None:
    """-> what the ux-reviewer brief needs of the screenshot step: the picture folder, the changed UI files, whether shared
    styling changed, and whether the ux block also ran ux-shots. None unless `ui_shots_cmd` is set and a changed path is a UI path."""
    files = [n for n in changed if is_ui_path(n, cfg)]
    if not cfg.get(UI_SHOTS_CMD_KEY) or not files:
        return None
    return {
        "folder": ui_shots_round_folder(a.stage, "", cfg),
        "files": files,
        "shared": any(fnmatch.fnmatch(os.path.basename(n), g) for n in files for g in UI_SHARED_STYLE_GLOBS),
        "ux": has_ux,
    }


def ui_shots_brief(info, stage, cfg, suffix="") -> str:
    """The ux-reviewer brief text for a stage with screenshots from ui_shots.py (see ui_shots_info). `suffix` is the round suffix
    of the audit (`-2` on a re-audit), the same as the ux-shots step's id, so the brief names that round's folder."""
    screens = "every screen (shared styling changed)" if info["shared"] else "the changed screens"
    # the fix round's ui-shots step writes the round folder (`ui_shots_step` with the same suffix), not the round-1 folder
    folder = ui_shots_round_folder(stage, suffix, cfg) if suffix else info["folder"]
    text = (
        f" The screenshots of the changed UI are done for you by script in `{folder}`, for the changed files "
        f"{', '.join(f'`{f}`' for f in info['files'])}: read the pictures of {screens} first. "
        "A screen the stage changed that you could not see: do not write CLEAN. Put a line `UNVERIFIED: <screen>: <how to reach it>` "
        "in your report and answer VERDICT: FIXES."
    )
    if info["ux"]:
        text += f" The ux flow screenshots are in .work/{stage}/ux-shots{suffix}/ (SUMMARY.md)."
    return text
