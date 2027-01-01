"""The task-list checks of a stage for the Graph: TASKS.md unreadable or with bad `Depends:` lines,
and the max_tasks limit. Each returns the ask_main action or None."""

import os
import re
from pathlib import Path

from .configuration import EV_REPORT, KIND_FIX_PLAN, PLAN_FILE, STARTED_EVENTS, TASKS_FILE, project
from .plan_limit_rule import in_phase_dir, limit_rule_text
from .steps_fields import dispatch_kinds, step_kind
from .tasks import depends_problem, duplicate_problem, form_problem, stray_problem, unread_problem


def task_list_problem(a, tm, tasks, evs):
    """-> ask_main dict when TASKS.md is unreadable, has no `Graph: depends` header or a row that cannot be read,
    is over the max_tasks limit or has bad `Depends:` lines, else None."""
    if msg := form_problem(tm) or unread_problem(tm) or duplicate_problem(tm) or stray_problem(tm) or depends_problem(tasks):
        return {"action": "ask_main", "message": f"{TASKS_FILE}: {msg}"}
    if not tasks and os.path.exists(tm) and re.search(r"task-\d+", Path(tm).read_text(encoding="utf-8")):
        return {"action": "ask_main", "message": f"{TASKS_FILE} names tasks but none parsed (bad format?)"}
    return limit_problem(a, tasks, evs)


def limit_problem(a, tasks, evs):
    """-> ask_main dict when more tasks than `max_tasks` have not started (started tasks do not count: a running phase can take a fix task; a fix round's tasks come on top), else None."""
    cfg = project(a.dir)
    limit = int(cfg.get("max_tasks") or 0)
    if not limit:
        return None
    began = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    waiting = [t for t in tasks if t["id"] not in began]
    kinds = dispatch_kinds(evs)
    if len(waiting) <= limit or any(e["ev"] == EV_REPORT and step_kind(e, kinds) == KIND_FIX_PLAN for e in evs):
        return None
    msg = f"{TASKS_FILE} has {len(waiting)} tasks not yet started, the limit is {limit} (max_tasks in pipeline.json): split the stage into phases ({PLAN_FILE}) or two stages; {limit_rule_text(cfg, in_phase_dir(a.dir))}"
    return {"action": "ask_main", "message": msg}
