"""The prompt sentences of a feature phase: where the phase context file is, and the carried-items rule for a phase after the first."""

import os

from . import plan_files as pf
from .configuration import (
    AUDITS_DIR,
    CARRIED_NOT_NEEDED,
    CARRIED_SECTION,
    DEVIATION_TAG,
    DOCS_STALE_TAG,
    FAIL,
    PHASES_DIR,
    REPORTS_DIR,
    TASKS_FILE,
)


def ctx_path(a, phase) -> str:
    return os.path.join(pf.feature_dir(a), "phases", phase["dir"], "plan-context.md")


def ctx_sentence(a, phase) -> str:
    if not os.path.exists(ctx_path(a, phase)):
        return ""
    return (
        f"Read .work/{a.feature}/phases/{phase['dir']}/plan-context.md first: a script-made digest (decisions, what earlier phases merged, likely files); "
        f"treat "
        f"it as hints to verify, not as truth. "
    )


def carried_sentence(a, phase) -> str:
    """For a phase after the first: the rule to read the earlier phases' reports, audits and TASKS.md, and to write the carried-items section. "" for the first
    phase."""
    from .phase_context import earlier_rows

    earlier = earlier_rows(pf.feature_dir(a), phase)
    if not earlier:
        return ""
    where = ", ".join(f"{PHASES_DIR}/{r['dir']}/{REPORTS_DIR}" for r in earlier)
    audits = ", ".join(f"{PHASES_DIR}/{r['dir']}/{AUDITS_DIR}" for r in earlier)
    return (
        f"Before you plan, read what the earlier phases left: the {FAIL}, {DEVIATION_TAG} and {DOCS_STALE_TAG} lines of their reports ({where}), their audits "
        f"({audits}), "
        f"and their {TASKS_FILE} (the context digest, when given above, summarizes them; verify it). Then write a `## {CARRIED_SECTION}` section "
        f"in this phase's {TASKS_FILE}: one bullet per item carried from them, "
        f"either a task of this phase (`- task-N ...`) or `- {CARRIED_NOT_NEEDED} reason`. "
        f"plan.py check rejects a later phase {TASKS_FILE} without that section. "
    )
