"""Depends-graph and orphan-task checks for plan_check. `cycle:` (a task whose depends chain leads back to itself) and `orphan-task:`: a task-N.md file in the stage folder that TASKS.md does not list (a replan dropped the task). Both are errors. Shared-path order is judged on the same closure (plan_check_publish.overlap_problems)."""

import os
import re

from .configuration import TASKS_FILE

ORPHAN_KIND = "orphan-task"
TASK_FILE_RE = re.compile(r"task-\d+\.md")  # a task file of the stage folder (other names are not task files)


def depends_closure(ents) -> dict[str, set]:
    """-> {task id: every id it waits for, directly or through other tasks}, from the `depends` of each entry.

    An old-form entry carries its derived depends.
    """
    by = {e["id"]: e for e in ents}
    out: dict[str, set] = {}
    for e in ents:
        seen: set = set()
        todo = list(e.get("depends", []))
        while todo:
            t = todo.pop()
            if t not in seen:
                seen.add(t)
                todo += by[t].get("depends", []) if t in by else []
        out[e["id"]] = seen
    return out


def cycle_problems(ents) -> list[str]:
    """-> one error per task whose depends chain leads back to itself; [] when the graph has no cycle."""
    closure = depends_closure(ents)
    return [f"{e['id']}: depends on a cycle (its depends chain leads back to {e['id']})" for e in ents if e["id"] in closure[e["id"]]]


def orphan_problems(d, ents) -> list[str]:
    """-> one `orphan-task:` error naming every task-N.md file of folder D that TASKS.md (ents) does not list; [] when none."""
    if not os.path.isdir(d):
        return []
    listed = {e["id"] for e in ents}
    names = sorted(os.path.splitext(n)[0] for n in os.listdir(d) if TASK_FILE_RE.fullmatch(n))
    orphans = [n for n in names if n not in listed]
    if not orphans:
        return []
    return [f"{ORPHAN_KIND}: {', '.join(orphans)} has a task file but no {TASKS_FILE} entry (a replan may have dropped it)"]
