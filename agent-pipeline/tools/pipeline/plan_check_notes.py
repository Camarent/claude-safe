"""plan.py check: carried-over and backlog notes, and the max_tasks and phase_size limits of a stage."""

import os
import re
from pathlib import Path

from .configuration import BACKLOG_NOTES_PATH, CARRIED_NOT_NEEDED, CARRIED_SECTION, PLAN_FILE, project
from .plan_check_task import workspace as workspace
from .plan_files import is_later_phase, started_tasks, task_paths, tasks_path
from .plan_limit_rule import in_phase_dir, limit_rule_text
from .tasks import parse_tasks


def limit_problems(d, ents) -> list[str]:
    """-> [max_tasks problem, phase-size problem] when more tasks than a limit have not started (started tasks do not count: a running phase can take a fix task). A stage outside a phases/ folder is also held to `phase_size`. Counts what the runner counts (`parse_tasks`: also table rows and `ops-N` steps), not only the plan.py bullets ENTS."""
    cfg = project(workspace(d))
    limit, size = int(cfg.get("max_tasks") or 0), int(cfg.get("phase_size") or 0)
    if not limit and not size:
        return []
    began = started_tasks(d)
    waiting = [t for t in parse_tasks(tasks_path(d)) if t["id"] not in began] or [e for e in ents if e["id"] not in began]
    probs = []
    msg = limit_problem(d, len(waiting))
    if msg:
        probs.append(msg)
    if size and len(waiting) > size and not in_phase_dir(d):
        probs.append(
            f"phase-size: {len(waiting)} tasks not yet started in a stage outside phases/, {limit_rule_text(cfg, False)}: split the work into phases ({PLAN_FILE}) or keep the stage at {size} tasks"
        )
    return probs


def limit_problem(d, waiting_count) -> str:
    """-> the max_tasks message when WAITING_COUNT tasks not yet started would exceed the limit, "" when within it (or no limit set). The rule text comes from limit_rule_text."""
    cfg = project(workspace(d))
    limit = int(cfg.get("max_tasks") or 0)
    if not limit or waiting_count <= limit:
        return ""
    rule = limit_rule_text(cfg, in_phase_dir(d))
    return f"{waiting_count} tasks not yet started in one stage, the limit is {limit} (max_tasks): merge tasks, or split the work into phases ({PLAN_FILE}) or two stages; {rule}"


def carried_problems(d, ents) -> list[str]:
    """A phase after the first: TASKS.md needs a `## Carried from earlier phases` section; each bullet in it names a task of this stage or says `not needed: reason`.
    The backlog-notes file (workspace root) adds: each of its bullets naming a path of this stage needs such a bullet too (`carried-notes:`)."""
    if not is_later_phase(tasks_path(d)):
        return []
    heading = f"## {CARRIED_SECTION}"
    lines = Path(tasks_path(d)).read_text(encoding="utf-8", errors="replace").splitlines()
    if heading not in lines:
        missing = f"{heading} section missing: list each item carried from earlier phases as a task or `{CARRIED_NOT_NEEDED} reason`"
        return [missing, *_backlog_notes_problems(d, ents, [])]
    body = []
    for x in lines[lines.index(heading) + 1 :]:
        if x.startswith("## "):
            break
        if x.startswith("- "):
            body.append(x)
    if not body:
        empty = f"{heading} section has no items: write one `- task-N ...` or `- {CARRIED_NOT_NEEDED} reason` line per carried item"
        return [empty, *_backlog_notes_problems(d, ents, [])]
    ids = {e["id"] for e in ents}
    probs = [f"{heading}: `{x[2:]}` is neither a task of this stage nor `{CARRIED_NOT_NEEDED} reason`" for x in body if not _carried_ok(x, ids)]
    return probs + _backlog_notes_problems(d, ents, [x for x in body if _carried_ok(x, ids)])


def _carried_ok(x, ids) -> bool:
    """True when a Carried bullet X names a task of the stage (IDS) or says `not needed: reason`."""
    if CARRIED_NOT_NEEDED in x and x.split(CARRIED_NOT_NEEDED, 1)[1].strip():
        return True
    return any(t in ids for t in re.findall(r"task-\d+", x))


def _backlog_notes_problems(d, ents, ok_bullets) -> list[str]:
    """Each bullet of the backlog-notes file that names a path (or its file name) of this stage's tasks needs one valid Carried bullet (OK_BULLETS); the file absent gives none.
    The match is count-based: Carried bullets name no path, so N valid bullets cover N notes items and the rest are flagged."""
    path = os.path.join(workspace(d), BACKLOG_NOTES_PATH)
    if not os.path.isfile(path):
        return []
    items = [x for x in Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("- ")]
    named = _notes_naming_paths(d, ents, items)
    return [
        f"carried-notes: `{x[2:]}` names a path of this stage: add a `- task-N ...` or `- {CARRIED_NOT_NEEDED} reason` line to `## {CARRIED_SECTION}`"
        for x in named[len(ok_bullets) :]
    ]


def _notes_naming_paths(d, ents, items) -> list[str]:
    """-> the backlog-notes bullets that name a path (or its file name) of this stage's tasks, in file order."""
    paths = {p for e in ents for p in task_paths(d, e["id"]) if p}
    # whole-token match of the path or its file name, never a substring (`a` must not match `data`)
    names = {n for p in paths for n in (p, os.path.basename(p)) if n}
    return [x for x in items if any(re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w-])", x) for n in names)]
