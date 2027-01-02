"""Small-batch audit: a small stage (audit_shape) gets one combined arch audit, with the sec checklist in its prompt, instead of audit-sec and audit-arch."""

import os

from .configuration import DEFAULT_AGENTS_DIR, ENV_AGENTS_DIR, EV_DISPATCH, SMALL_BATCH_AUDIT_MAX_TASKS, SMALL_BATCH_KEY, TASK_FOLDER_KEY, WORK_DIR
from .configuration.status_marks import FINDING_AREA_SECURITY
from .task_text import has_fix_origin
from .util import read_text

COMBINED_FLAG = "combined_audit"  # key in the audit flags: True when the stage runs the combined audit
ARCH_AGENT = "arch-auditor"
SEC_AGENT = "sec-auditor"


def covers_security(role: str, evs: list[dict]) -> bool:
    """-> True for the sec audit, and for the arch audit of a stage whose log EVS dispatched no sec-auditor (the combined small-batch audit)."""
    return role == SEC_AGENT or (role == ARCH_AGENT and not any(e.get("ev") == EV_DISPATCH and e.get("role") == SEC_AGENT for e in evs))


def batch_max(cfg) -> int:
    """-> the most counted tasks a stage may have and still get the combined audit: the `small_batch_audit_max_tasks` setting, default SMALL_BATCH_AUDIT_MAX_TASKS."""
    value = cfg.get(SMALL_BATCH_KEY)
    return SMALL_BATCH_AUDIT_MAX_TASKS if value is None else int(value)


def task_folder(a, task: dict) -> str:
    """-> the folder that holds the files of TASK: the one of its phase, which a finish phase names for the tasks of the phases before it, else the stage's."""
    return task.get(TASK_FOLDER_KEY) or os.path.join(a.dir, WORK_DIR, a.stage)


def counted_tasks(a, tasks) -> list[dict]:
    """-> TASKS without the fix-plan ones (task file header `Origin: fix-plan`): a fix round does not make a small stage a big batch."""
    return [t for t in tasks if not has_fix_origin(read_text(os.path.join(task_folder(a, t), t.get("id", "") + ".md")))]


def combined_clause(flags, ag) -> str:
    """-> the prompt sentence that gives the combined arch audit the sec-auditor checklist, by naming its agent file. "" for every other audit."""
    if not flags.get(COMBINED_FLAG) or ag != ARCH_AGENT:
        return ""
    agents_dir = os.environ.get(ENV_AGENTS_DIR) or DEFAULT_AGENTS_DIR
    name = SEC_AGENT + ".md"
    agent_file = os.path.join(agents_dir, name) if agents_dir else name  # no agents dir known: name the file only
    return f' This stage is a small batch: this one audit covers security too. Read {agent_file} (the sec-auditor agent file) and apply its Check list to the stage changes, nothing else of that file. Never print secrets or personal data: cite file:line and the kind only. Report security findings like any other finding, each with `"area": "{FINDING_AREA_SECURITY}"` in its `findings` entry: one of those opens a fix round also when it is risky.'
