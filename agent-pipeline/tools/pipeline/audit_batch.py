"""Small-batch audit: a small stage (audit_shape) gets one combined arch audit, with the sec checklist in its prompt, instead of audit-sec and audit-arch."""

import os
from collections.abc import Collection

from .configuration import DEFAULT_AGENTS_DIR, ENV_AGENTS_DIR, EV_DISPATCH, EV_PLANNED, SMALL_BATCH_AUDIT_MAX_TASKS, SMALL_BATCH_KEY, TASK_FOLDER_KEY, WORK_DIR
from .configuration.status_marks import FINDING_AREA_SECURITY
from .plan_files import times_replanned
from .task_text import has_fix_origin
from .util import read_text

COMBINED_FLAG = "combined_audit"  # key in the audit flags: True when the stage runs the combined audit
ARCH_AGENT = "arch-auditor"
SEC_AGENT = "sec-auditor"


def covers_security(role: str, evs: list[dict]) -> bool:
    """-> True for the sec audit, and for the arch audit of a stage whose log EVS dispatched no sec-auditor since it was planned (the combined audit)."""
    return role == SEC_AGENT or (role == ARCH_AGENT and not any(e.get("ev") == EV_DISPATCH and e.get("role") == SEC_AGENT for e in since_planned(evs)))


def since_planned(evs: list[dict]) -> list[dict]:
    """-> the events of EVS since the stage was planned again in place, all when it was not."""
    last = max((n for n, e in enumerate(evs) if e.get("ev") == EV_PLANNED), default=-1)
    return evs[last + 1 :]


def batch_max(cfg) -> int:
    """-> the most counted tasks a stage may have and still get the combined audit: the `small_batch_audit_max_tasks` setting, default SMALL_BATCH_AUDIT_MAX_TASKS."""
    value = cfg.get(SMALL_BATCH_KEY)
    return SMALL_BATCH_AUDIT_MAX_TASKS if value is None else int(value)


def task_folder(a, task: dict) -> str:
    """-> the folder that holds the files of TASK: the one of its phase, which a finish phase names for the tasks of the phases before it, else the stage's."""
    return task.get(TASK_FOLDER_KEY) or os.path.join(a.dir, WORK_DIR, a.stage)


def _task_file(a, task: dict) -> str:
    return os.path.join(task_folder(a, task), task.get("id", "") + ".md")


def has_file(a, task: dict) -> bool:
    return os.path.isfile(_task_file(a, task))


def is_fix(a, task: dict) -> bool:
    """-> True when the file of TASK says that a fix plan wrote it (header `Origin: fix-plan`)."""
    return has_fix_origin(read_text(_task_file(a, task)))


def task_key(a, task: dict) -> str:
    """-> what names TASK among all plans of its feature: its phase folder, how many finished plans of that were moved aside, and its id."""
    folder = os.path.abspath(task_folder(a, task))
    again = times_replanned(folder)
    return f"{os.path.relpath(folder, os.path.join(os.path.abspath(a.dir), WORK_DIR))}{f'#{again}' if again else ''}/{task.get('id', '')}"


def counted_tasks(a, tasks, known: Collection[str] | None = None) -> list[dict]:
    """-> TASKS without the fix-plan ones: a fix round does not make a small stage a big batch. When the cleanup deleted the file of a task, KNOWN, the keys an
    earlier count holds, says whether it was one."""
    return [t for t in tasks if (not is_fix(a, t) if known is None or has_file(a, t) else task_key(a, t) in known)]


def combined_clause(flags, ag) -> str:
    """-> the prompt sentence that gives the combined arch audit the sec-auditor checklist, by naming its agent file. "" for every other audit."""
    if not flags.get(COMBINED_FLAG) or ag != ARCH_AGENT:
        return ""
    agents_dir = os.environ.get(ENV_AGENTS_DIR) or DEFAULT_AGENTS_DIR
    name = SEC_AGENT + ".md"
    agent_file = os.path.join(agents_dir, name) if agents_dir else name  # no agents dir known: name the file only
    return f' This stage is a small batch: this one audit covers security too. Read {agent_file} (the sec-auditor agent file) and apply its Check list to the stage changes, nothing else of that file. Never print secrets or personal data: cite file:line and the kind only. Report security findings like any other finding, each with `"area": "{FINDING_AREA_SECURITY}"` in its `findings` entry: one of those opens a fix round also when it is risky.'
