"""How big the audit fix work is: whether the fixes are small, and how many fix rounds a stage gets."""

import os

from . import plan_files
from .configuration import FIX_ROUNDS_MAX, REPORT_ONLY_FIX_ROUNDS, WORK_DIR
from .task_text import is_audit_fix
from .util import read_text


def small_fix(a, tasks, flags) -> bool:
    """True when the fix tasks (header `Audit-fix: yes`, else all tasks) have no Sonnet owner or reviewer and effort is not high.

    Small, mechanical fixes get a Haiku re-check."""
    stage_dir = os.path.join(a.dir, WORK_DIR, a.stage)
    fixes = [t for t in tasks if is_audit_fix(read_text(os.path.join(stage_dir, t["id"] + ".md")))] or tasks
    return not any(t["owner_sonnet"] or t["review_sonnet"] for t in fixes) and flags["effort"] != "high"


def fix_rounds(a, tasks) -> int:
    """Fix rounds the audits of this stage get: REPORT_ONLY_FIX_ROUNDS when every task is `Type: report` (a file deliverable), else FIX_ROUNDS_MAX."""
    return (
        REPORT_ONLY_FIX_ROUNDS
        if bool(tasks) and all(plan_files.task_type_of(getattr(a, "dir", "."), a.stage, t.get("id", "")) == "report" for t in tasks)
        else FIX_ROUNDS_MAX
    )
