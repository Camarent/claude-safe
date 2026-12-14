"""`cs-plan check` rules for the task header `Type:` and `Inputs:`, and the validator rule of `Type: report` tasks."""

import os
import re
import shutil

from . import gitx
from .configuration import TOOLS_DIR, project, repo_dir
from .configuration.layout import WORK_DIR
from .plan_files import TASK_TYPES, PlanError, paths_in, stage_dir, task_inputs, task_outputs, task_type
from .stagedir import workspace_of
from .util import read_text

EXISTENCE_RE = re.compile(r"^\s*(?:test\s+-[sfeSFE]\b|\[\s+-[sfeSFE]\b|ls\b)")  # a bare file-exists check, not a validator
AFTER_RE = re.compile(r"^after:task-\d+:")  # output of an earlier task of the stage: not there yet, not checked


def _tool_found(name, repo):
    return bool(shutil.which(name)) or any(os.path.exists(os.path.join(b, name)) for b in (repo, os.path.join(repo, "scripts"), TOOLS_DIR))


def _stage_listed(d, ents):
    """-> the paths the stage's tasks list under Predicted paths (a path the plan makes, so not checked here)."""
    listed = set()
    for e in ents or []:
        f = os.path.join(d, e["id"] + ".md")
        if os.path.exists(f):
            listed.update(paths_in(read_text(f)))
    return listed


def _depended_outputs(d, tid, ents):
    """-> the Outputs paths of the tasks TID lists under Depends: (a path a task this one waits for makes, so not checked here)."""
    me: dict = next((x for x in ents if x["id"] == tid), {})
    made = set()
    for dep in me.get("depends", []):
        f = os.path.join(d, dep + ".md")
        if os.path.exists(f):
            made.update(task_outputs(read_text(f)))
    return made


def _names_path(item, text) -> bool:
    """-> True when ITEM occurs in TEXT as a whole path (not as the prefix of `out/data.csv.bak` or `x/out/data.csv`)."""
    return re.search(r"(?<![\w/.-])" + re.escape(item) + r"(?![\w/-]|\.\w)", text) is not None


def _manual_excuse(item, tid, ents):
    """-> "" when an ops-N manual row of ENTS names ITEM and TID depends on that row, else the problem text."""
    me: dict = next((x for x in ents if x["id"] == tid), {})
    rows = [x for x in ents if x["id"].startswith("ops-") and _names_path(item, x.get("manual", ""))]
    if not rows:
        return f"{tid}: input {item} does not exist and no ops-N manual row of the stage names it (add a manual row naming it, and list its id in Depends:)"
    if not any(x["id"] in me.get("depends", []) for x in rows):
        return f"{tid}: input {item} is named by {rows[0]['id']} but {tid} does not list {rows[0]['id']} in Depends:"
    return ""


def _share_state(repo, path) -> str:
    """-> "ignored" when git ignores PATH in REPO, "untracked" when git does not list it, "" when it is tracked or REPO is no git work tree (not checked)."""
    if gitx.ignored(repo, [path]):
        return "ignored"
    return "untracked" if gitx.try_out(repo, "ls-files", "--", path) == "" else ""


def _share_problem(d, tid, item, state) -> str:
    """-> the `inputs-ignored:` plan error for an existing Inputs path git does not share, naming the copy step."""
    stage = os.path.basename(os.path.normpath(d))
    where = f"the {WORK_DIR}/ work folder is git-ignored" if item.startswith(WORK_DIR + "/") else f"{state} in git"
    return (
        f"inputs-ignored: {tid}: input {item} exists but is {where}, so a clean checkout lacks it; "
        f"copy it to a tracked path with `cs-plan copy-input --stage {stage} --src {item} --dest <tracked path>` and name the copy in Inputs:"
    )


def copy_tracked_input(workspace, repo, src, dest) -> str:
    """Copy SRC (relative to WORKSPACE or absolute) to DEST (relative to WORKSPACE) and -> the DEST path to write in Inputs:. Refuses a DEST in the work folder, git-ignored, or already there."""
    source = src if os.path.isabs(src) else os.path.join(workspace, src)
    if not os.path.isfile(source):
        raise PlanError(f"copy-input: input {src} not found (relative paths are taken from {workspace})")
    rel = os.path.normpath(dest)
    if os.path.isabs(rel) or rel.split(os.sep)[0] == WORK_DIR:
        raise PlanError(f"copy-input: --dest {dest} must be a relative path outside the {WORK_DIR}/ work folder (git-ignored)")
    if rel.split(os.sep)[0] == os.pardir:
        raise PlanError(f"copy-input: --dest {dest} must stay inside the workspace (no leading ../)")
    target = os.path.join(workspace, rel)
    real_top = os.path.realpath(workspace)
    real_parent = os.path.realpath(os.path.dirname(target))
    if real_parent != real_top and not real_parent.startswith(real_top + os.sep):
        raise PlanError(f"copy-input: --dest {dest} resolves through a symlink outside the workspace; pick a path inside it")
    if os.path.islink(target):  # a dangling link passes os.path.exists, and copy2 would write through it
        raise PlanError(f"copy-input: --dest {dest} is a symlink; pick a new path that is not a link")
    if gitx.ignored(repo, [target]):
        raise PlanError(f"copy-input: --dest {dest} is git-ignored; pick a tracked path")
    if os.path.exists(target):
        raise PlanError(f"copy-input: --dest {dest} already exists; pick a new path")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copy2(source, target)
    return rel


def cmd_copy_input(a) -> int:
    """cs-plan copy-input: print the tracked path a copy of the Inputs file SRC is made to (see copy_tracked_input)."""
    top = workspace_of(stage_dir(a))
    print(copy_tracked_input(top, repo_dir(top, project(top)), a.src, a.dest))
    return 0


def check_type_inputs(d, tid, repo, workspace, ents=None) -> list[str]:
    """Problems for one task file: an unknown `Type:` value, and each `Inputs:` entry that does not exist (path relative to the workspace or absolute; `tool:<name>` on PATH or a repo script). ENTS (the stage entries, optional) lets a missing path that no task of the stage lists pass when an ops-N manual row names it and this task depends on that row."""
    text = read_text(os.path.join(d, tid + ".md"))
    probs = []
    kind = task_type(text)
    if kind not in TASK_TYPES:
        probs.append(f"{tid}: Type: {kind!r} is not one of {', '.join(TASK_TYPES)}")
    listed = _stage_listed(d, ents) | _depended_outputs(d, tid, ents) if ents is not None else set()
    for item in task_inputs(text):
        if AFTER_RE.match(item):
            continue
        if item.startswith("tool:"):
            if not _tool_found(item[5:], repo):
                probs.append(f"{tid}: input {item} not found (not on PATH, not a script of the repo)")
        elif not os.path.exists(os.path.join(workspace, item)) and item not in listed:
            why = _manual_excuse(item, tid, ents) if ents is not None else f"{tid}: input {item} does not exist (relative paths are taken from {workspace})"
            if why:
                probs.append(why)
        elif os.path.exists(os.path.join(workspace, item)) and item not in listed:
            state = _share_state(repo, os.path.join(workspace, item))
            if state:
                probs.append(_share_problem(d, tid, item, state))
    return probs


def check_report_validator(d, tid) -> list[str]:
    """Problems for one `Type: report` task file: every `Test:` command is a bare existence check."""
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "report":
        return []
    cmds = [c for m in re.finditer(r"(?m)^Test:\s*(.*)$", text) for c in re.split(r"&&|;", m[1]) if c.strip()]
    if cmds and all(EXISTENCE_RE.match(c) for c in cmds):
        return [f"{tid}: report task needs a validator script in Test: (row counts, required columns, totals add up), not just file existence"]
    return []
