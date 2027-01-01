"""The fix plan after an examiner replans the entries that failed and no other: the brief text that asks for it, and the start check that reads it back."""

from collections.abc import Collection

from .configuration import AUDIT_STEP_PREFIX, EV_REPORT, EV_SKIP, FIXES
from .configuration.entry_flow import (
    ENTRY_HEADER,
    EXAMINER_STEP_PREFIX,
    FIX_SCOPE_PREFIX,
    OFF_ENTRY_HEADING,
)
from .feature_entries import entries_of_text, entries_text, entry_of_step, feature_of_stage_dir, folder_entries, stage_entries

_SECURITY_CLAUSE = (
    " The exception: a critical or high finding there, or one without a severity word, in the report of the audit that covers security (the sec audit, or the "
    "arch audit when no sec audit ran). It is not in the backlog: plan it."
)


def entries_clause(root: str, stage: str) -> str:
    """-> the fix-plan brief text with the entries of the feature, and the rule that a spec fault replans its entry only."""
    entries = stage_entries(root, stage)
    if not entries:
        return ""
    return (
        f" A fix task for a backlog entry gets the header line `{ENTRY_HEADER}: <id>`. When a finding is about the spec (the task text asked for the "
        f"wrong thing), replan that entry only: write new tasks for it, and leave the tasks of every other entry as they are. Skip the report section "
        f"`{OFF_ENTRY_HEADING}`: a script filed it to the backlog.{_SECURITY_CLAUSE} The entries of this feature, each "
        f"already built and merged, so only a finding gets a task:\n{entries_text(entries)}\n"
    )


def _exam_verdicts(evs: list[dict]) -> tuple[dict[str, str], bool]:
    """-> ({entry id: the last first-look verdict of its examiner}, whether another audit asked for fixes too), from the stage log EVS; a step the owner
    skipped counts for neither. ({}, False) once a second look ran: a later fix plan is not about the examiners."""
    looks: dict[str, str] = {}
    others: dict[str, str] = {}
    for e in evs:
        task = str(e.get("task") or "")
        if e.get("ev") not in (EV_REPORT, EV_SKIP) or not task.startswith(AUDIT_STEP_PREFIX):
            continue
        entry = entry_of_step(task)
        if entry and task != EXAMINER_STEP_PREFIX + entry:
            return {}, False
        (looks if entry else others)[entry or task] = e.get("verdict", "") if e["ev"] == EV_REPORT else ""
    return looks, FIXES in others.values()


def scope_problems(d: str, evs: list[dict], texts: dict[str, str], wrong: Collection[str] = ()) -> list[str]:
    """-> the `fix-scope:` problems of the fix-plan round that answers the examiners, TEXTS being the task files it added to stage folder D: an entry they
    failed that no task names, and, when only examiners asked for fixes, a task for an entry they found met. WRONG: the entries whose every finding the
    plan drops as wrong; they need no task."""
    looks, others = _exam_verdicts(evs)
    failed = {entry for entry, verdict in looks.items() if verdict == FIXES}
    if not failed:
        return []
    entries = folder_entries(feature_of_stage_dir(d))
    planned = {tid: {e.id for e in entries_of_text(entries, text)} for tid, text in texts.items()}
    probs = [
        f"{FIX_SCOPE_PREFIX} the examiner failed {entry}, but no fix task has the header line `{ENTRY_HEADER}: {entry}`"
        for entry in sorted(failed - set(wrong) - set().union(*planned.values()))
    ]
    if not others:
        probs += [
            f"{FIX_SCOPE_PREFIX} {tid} plans {', '.join(sorted(ids))}, which the examiners did not fail: replan only {', '.join(sorted(failed))}"
            for tid, ids in planned.items()
            if ids and not ids & failed
        ]
    return probs
