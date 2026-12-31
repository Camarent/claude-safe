"""cs-plan drop-task: remove a task that a fix plan added and nobody started, so a plan that is written again can put several tasks into one."""

import os

from . import plan_files as pf
from . import plan_rows
from .task_text import has_fix_origin
from .util import read_text


def cmd_drop_task(a) -> int:
    """Remove task-N of the stage: its row, its file and the dependencies on it. PlanError for a task that is unknown, started, or not from a fix plan."""
    d = pf.stage_dir(a)
    tid = f"task-{int(a.id)}"
    path = os.path.join(d, tid + ".md")
    ents = plan_rows.entries_to_write(d)
    if tid not in [e["id"] for e in ents]:
        raise pf.PlanError(f"unknown task {tid} in {d}")
    if tid in pf.started_tasks(d):
        raise pf.PlanError(f"{tid} already started: the lead skips a started task, it is not dropped")
    if not has_fix_origin(read_text(path)):
        raise pf.PlanError(f"{tid} is no task of a fix plan: only a task that a fix plan added can be dropped")
    left = [e for e in ents if e["id"] != tid]
    for e in left:
        for key in ("depends", "depends_written"):
            e[key] = [dep for dep in e[key] if dep != tid]
    os.remove(path)
    pf.write_tasks(d, left)
    print(f"dropped {tid}")
    return 0
