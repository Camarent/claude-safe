"""The task-list checks of a stage for the Graph: TASKS.md unreadable or with bad `Depends:` lines,
and the max_tasks limit. Each returns the ask_main action or None."""

import os
import re
from pathlib import Path

from .configuration import EV_REPORT, KIND_FIX_PLAN, PLAN_EXTRA_TASKS_ALLOWED, STARTED_EVENTS, TASKS_FILE, project
from .event_cause import EV_ASK
from .plan_limit_rule import in_phase_dir, is_manual, limit_rule_text
from .steps_fields import dispatch_kinds, step_kind
from .tasks import depends_problem, duplicate_problem, form_problem, stray_problem, unread_problem

LIMIT_ASK = "tasks not yet started, the limit is"  # the words of the ask about the size of a plan
ASKED_COUNT_RE = re.compile(rf"(\d+) {LIMIT_ASK}")


def task_list_problem(a, tm, tasks, evs):
    """-> ask_main dict when TASKS.md is unreadable, has no `Graph: depends` header or a row that cannot be read,
    is over the max_tasks limit or has bad `Depends:` lines, else None."""
    if msg := form_problem(tm) or unread_problem(tm) or duplicate_problem(tm) or stray_problem(tm) or depends_problem(tasks):
        return {"action": "ask_main", "message": f"{TASKS_FILE}: {msg}"}
    if not tasks and os.path.exists(tm) and re.search(r"task-\d+", Path(tm).read_text(encoding="utf-8")):
        return {"action": "ask_main", "message": f"{TASKS_FILE} names tasks but none parsed (bad format?)"}
    return limit_problem(a, tasks, evs)


def limit_problem(a, tasks, evs):
    """-> ask_main dict when more tasks than `max_tasks` and its margin have not started, else None. The plan is done, so a run after the
    ask goes on; the lead is asked again only when the count passes the last one asked about by the margin. Started tasks do not count (a running
    phase can take a fix task), nor do manual steps; a fix round's tasks come on top."""
    cfg = project(a.dir)
    limit = int(cfg.get("max_tasks") or 0)
    if not limit:
        return None
    began = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    waiting = [t for t in tasks if t["id"] not in began and not is_manual(t)]
    kinds = dispatch_kinds(evs)
    asked = [int(m[1]) for e in evs if e.get("ev") == EV_ASK and (m := ASKED_COUNT_RE.search(e.get("message", "")))]
    if len(waiting) <= max([limit, *asked[-1:]]) + PLAN_EXTRA_TASKS_ALLOWED or any(e["ev"] == EV_REPORT and step_kind(e, kinds) == KIND_FIX_PLAN for e in evs):
        return None
    msg = f"{TASKS_FILE} has {len(waiting)} {LIMIT_ASK} {limit} (setting max_tasks). The plan is kept: start the run again to run all of them, or take tasks out first; {limit_rule_text(cfg, in_phase_dir(a.dir))}"
    return {"action": "ask_main", "message": msg}
