"""A fix plan answers every audit that asked for fixes: the clause of the fix-plan brief that asks for it, and the start check that reads it back.

An audit that said FIXES was once answered by a plan of its nits alone: the high finding of the report stayed in the code and nothing said so. Here each
fix task names the audit reports it answers, and a report no task names sends the plan back."""

import re

from .configuration import AUDIT_STEP_PREFIX, EV_DISPATCH, EV_REPORT, EV_SKIP, FIXES, KIND_FIX_PLAN, project
from .configuration.entry_flow import ANSWERS_HEADER, EXAMINER_STEP_PREFIX, FIX_COVER_KEY, FIX_COVER_PREFIX
from .plan_check_task import workspace
from .task_text import field

_ROUND_RE = re.compile(rf"{re.escape(KIND_FIX_PLAN)}-\d+")  # a fix plan that answers audits; one for a red test or a web test answers none
_STEP_RE = re.compile(r"[\w-]+")


def _audit(step: str) -> bool:
    """-> True for the step id of an audit that is no examiner: an examiner is answered by entry (fix_class.scope_problems)."""
    return step.startswith(AUDIT_STEP_PREFIX) and not step.startswith(EXAMINER_STEP_PREFIX)


def cover_clause(root: str, steps: list[str]) -> str:
    """-> the fix-plan brief text that asks each fix task to name the audit STEPS it answers; "" for a round without such an audit and when the project
    turned the check off."""
    audits = [s for s in steps if _audit(s)]
    if not audits or not project(root).get(FIX_COVER_KEY):
        return ""
    both = f" (two as `{ANSWERS_HEADER}: {audits[0]}, {audits[-1]}`)" if len(audits) > 1 else ""
    return (
        f" Plan the blocker and should-fix items of every report, not only its nits. Every fix task file gets the header line `{ANSWERS_HEADER}: <audit step>` "
        f"with each audit whose finding it fixes, of {', '.join(audits)}{both}. A script checks that each of these audits is answered by a task "
        f"(`{FIX_COVER_PREFIX}`). A finding you do not plan needs its reason in your report."
    )


def asking(evs: list[dict], step: str) -> list[str]:
    """-> the audit steps that fix-plan round STEP answers, from the stage log EVS: those whose last word was FIXES when the round first started, since the
    fix-plan round before it. A step the owner skipped asks for nothing. [] for a fix plan that answers no audit."""
    last: dict[str, str] = {}
    if not _ROUND_RE.fullmatch(step):
        return []
    for e in evs:
        task, ev = str(e.get("task") or ""), e.get("ev")
        if ev == EV_DISPATCH and task == step:
            break
        if ev == EV_DISPATCH and _ROUND_RE.fullmatch(task):
            last = {}
        elif ev in (EV_REPORT, EV_SKIP) and _audit(task):
            last[task] = e.get("verdict", "") if ev == EV_REPORT else ""
    return [task for task, word in last.items() if word == FIXES]


def _answers(step: str, named: set[str]) -> bool:
    """-> True when one of the NAMED audits is STEP or the audit STEP is a later run of (`audit-sec` answers `audit-sec-2`)."""
    return any(step == name or step.startswith(f"{name}-") for name in named)


def cover_problems(d: str, evs: list[dict], step: str, texts: dict[str, str]) -> list[str]:
    """-> one `fix-cover:` problem per audit that fix-plan round STEP answers and that no task of TEXTS ({task id: file text}, the tasks the round added to
    stage folder D) names in its answers header. [] for a round that added no task."""
    if not texts or not project(workspace(d)).get(FIX_COVER_KEY):  # a round that added no task is not judged here: its re-audit says FIXES again
        return []
    named = {name for text in texts.values() for value in field(text, ANSWERS_HEADER) for name in _STEP_RE.findall(value)}
    return [
        f"{FIX_COVER_PREFIX} {audit} said {FIXES}, but no fix task has the header line `{ANSWERS_HEADER}: {audit}`: plan its blocker and should-fix items"
        for audit in asking(evs, step)
        if not _answers(audit, named)
    ]
