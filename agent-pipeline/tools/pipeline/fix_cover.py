"""A fix plan answers every audit that asked for fixes: the clause of the fix-plan brief that asks for it, and the start check that reads it back.

An audit that said FIXES was once answered by a plan of its nits alone: the high finding of the report stayed in the code and nothing said so. Here each
fix task names the audit reports it answers, and a report no task names sends the plan back, unless a task drops it with a written reason."""

import re

from .configuration import AUDIT_ESCALATE_SUFFIX, AUDIT_STEP_PREFIX, EV_DISPATCH, EV_REPORT, EV_RETRY, EV_SKIP, FIXES, KIND_FIX_PLAN, project
from .configuration.entry_flow import ANSWERS_ASK, ANSWERS_HEADER, DROPPED_HEADER, EXAMINER_STEP_PREFIX, FIX_COVER_KEY, FIX_COVER_PREFIX
from .plan_check_task import workspace
from .task_text import field

_ROUND_RE = re.compile(rf"{re.escape(KIND_FIX_PLAN)}-\d+")  # a fix plan that answers audits; one for a red test or a web test answers none
_STEP_RE = re.compile(r"[\w-]+")
_DROPPED_RE = re.compile(r"`?([\w-]*\w)`?[\s:](.*)")  # `audit-sec - the reason`: the step, then the reason with its separator
_NO_REASON_RE = re.compile(r"\W*|\W*<[^>]*>\W*")  # nothing, or the unfilled `<reason>` of the brief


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
        f" Plan the blocker and should-fix items of every report, not only its nits. Every fix task file gets the header line {ANSWERS_ASK} "
        f"with each audit whose finding it fixes, of {', '.join(audits)}{both}. A script checks that each of these audits is answered by a task "
        f"(`{FIX_COVER_PREFIX}`). A finding you do not plan needs its reason in your report. An audit whose blocker and should-fix findings are all wrong: "
        f"check them against the code, then give one fix task file the header line `{DROPPED_HEADER}: <audit step> - <reason>`."
    )


def _name(step: str) -> str:
    """-> the audit step whose report STEP writes: the stronger rerun `audit-sec-opus` stands for `audit-sec`."""
    return step.removesuffix(AUDIT_ESCALATE_SUFFIX)


def _start(evs: list[dict], step: str) -> int:
    """-> the index in EVS of the first dispatch of fix-plan round STEP; the end of EVS when it did not start."""
    return next((i for i, e in enumerate(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == step), len(evs))


def _skipped(evs: list[dict]) -> set[str]:
    """-> the audits of EVS that the owner skipped and did not run again."""
    last = {_name(str(e.get("task") or "")): e["ev"] for e in evs if e.get("ev") in (EV_SKIP, EV_RETRY)}
    return {task for task, ev in last.items() if ev == EV_SKIP}


def asking(evs: list[dict], step: str) -> list[str]:
    """-> the audit steps that fix-plan round STEP answers, from the stage log EVS: those whose last word was FIXES when the round first started, since the
    fix-plan round before it. An audit the owner skipped, before or after the round started, asks for nothing. [] for a fix plan that answers no audit."""
    if not _ROUND_RE.fullmatch(step):
        return []
    last: dict[str, str] = {}
    start = _start(evs, step)
    for e in evs[:start]:
        task, ev = str(e.get("task") or ""), e.get("ev")
        if ev == EV_DISPATCH and _ROUND_RE.fullmatch(task):
            last = {}
        elif ev in (EV_REPORT, EV_SKIP) and _audit(task):
            last[_name(task)] = e.get("verdict", "") if ev == EV_REPORT else ""
    skipped = _skipped(evs[start:])
    return [task for task, word in last.items() if word == FIXES and task not in skipped]


def _answers(step: str, named: set[str]) -> bool:
    """-> True when one of the NAMED audits is STEP or the audit STEP is a later run of (`audit-sec` answers `audit-sec-2`)."""
    return any(step == name or step.startswith(f"{name}-") for name in map(_name, named))


def _dropped(text: str) -> set[str]:
    """-> the audits that task file TEXT drops with a reason (DROPPED_HEADER); one without a reason is not dropped."""
    return {m[1] for value in field(text, DROPPED_HEADER) if (m := _DROPPED_RE.match(value)) and not _NO_REASON_RE.fullmatch(m[2])}


def cover_problems(d: str, evs: list[dict], step: str, texts: dict[str, str]) -> list[str]:
    """-> one `fix-cover:` problem per audit that fix-plan round STEP answers and that no task of TEXTS ({task id: file text}, the tasks the round added to
    stage folder D) names in its answers header or drops with a reason. [] for a round that added no task."""
    if not texts or not project(workspace(d)).get(FIX_COVER_KEY):  # a round that added no task is not judged here: its re-audit says FIXES again
        return []
    named = {name for text in texts.values() for value in field(text, ANSWERS_HEADER) for name in _STEP_RE.findall(value)}
    named |= {name for text in texts.values() for name in _dropped(text)}
    return [
        f"{FIX_COVER_PREFIX} {audit} said {FIXES}, but no fix task has the header line `{ANSWERS_HEADER}: {audit}`: plan its blocker and should-fix items, "
        f"or drop a report that is wrong with `{DROPPED_HEADER}: {audit} - <reason>`"
        for audit in asking(evs, step)
        if not _answers(audit, named)
    ]
