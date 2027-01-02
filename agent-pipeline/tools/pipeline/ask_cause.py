"""Whose work an open ask of a stopped driver is: the project's code, a decision, or the pipeline (the classes of configuration.ask_causes).

Only a pipeline ask may start a fixer session (fixer_hook, backlog_drive). The class comes from the stage log alone: the report that left the
step open, its role, its verdict, the cause of its dispatch and its marks. Nothing known reads as pipeline: the fixer is there for a broken state.
"""

import os
from collections.abc import Iterable
from typing import NamedTuple

from .configuration import (
    CAUSE_OTHER,
    DEV,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    ORCH_LOG,
    SCRIPT,
    STEP_OK,
)
from .configuration.ask_causes import (
    ASK_CODE,
    ASK_DECISION,
    ASK_PIPELINE,
    CODE_REPORT_MARKS,
    CODE_SCRIPT_CAUSES,
    CODE_SCRIPT_STEPS,
    CODE_VERDICTS,
    FIXER_REASON_CAUSE,
    NO_REPORT_FILE,
)
from .configuration.status_marks import MARK_NO_FIX, MARK_PLAN_ERROR, MARK_PLAN_GAP, MARK_SPEC_CONFLICT
from .event_cause import cause, is_unclear
from .report_marks import marks
from .steps_history import history
from .util import read_jsonl, read_text


class AskCause(NamedTuple):
    """The class of an ask and the report event it was read from (None: no report says anything)."""

    kind: str  # ASK_CODE, ASK_DECISION or ASK_PIPELINE
    event: dict | None


def _script_kind(event: dict, dispatch: dict) -> str:
    """The class of a script step that did not pass: the project's checks are red, or the script could not do its work."""
    step = str(event.get("task") or "")
    runs_checks = cause(dispatch) in CODE_SCRIPT_CAUSES or step.startswith(CODE_SCRIPT_STEPS)
    if event.get("verdict") == FAIL and runs_checks:
        return ASK_CODE
    text = read_text(event.get("file") or "")
    return ASK_CODE if any(mark in text for mark in CODE_REPORT_MARKS) else ASK_PIPELINE


def _kind(event: dict, dispatch: dict) -> str | None:
    """The class of one report that did not pass; None for a dev that gives up without naming a fault of the plan: the report it answers decides."""
    if is_unclear(event):  # no report, a stub, a killed run: nothing was said about the code
        return ASK_PIPELINE
    said = marks(event)
    if said[MARK_SPEC_CONFLICT] or said[MARK_NO_FIX]:
        return ASK_DECISION
    if said[MARK_PLAN_ERROR] or said[MARK_PLAN_GAP]:
        return ASK_PIPELINE
    role = event.get("role")
    if role == DEV:
        return None
    if role == SCRIPT:
        return _script_kind(event, dispatch)
    return ASK_CODE if event.get("verdict") in CODE_VERDICTS.get(role, ()) else ASK_PIPELINE


def cause_of(evs: list[dict], ask: str) -> AskCause:
    """The class of ASK in the stage events EVS, read since its last retry from the newest report back: a dev that is done or gives up is passed
    over, any other step that passed ends the search."""
    mine = history(evs, ask)
    sent = {e.get("id"): e for e in mine if e["ev"] == EV_DISPATCH}
    newest = None
    for event in reversed([e for e in mine if e["ev"] == EV_REPORT]):
        if event.get("verdict") in STEP_OK:
            if event.get("role") == DEV:
                continue
            break
        newest = newest or event
        kind = _kind(event, sent.get(event.get("id")) or {"cause": CAUSE_OTHER})
        if kind is not None:
            return AskCause(kind, event)
    return AskCause(ASK_PIPELINE, newest)


def not_for_fixer(folder: str | os.PathLike[str], asks: Iterable[str]) -> dict[str, str]:
    """-> {ask: why no fixer session may start on it, as one line for the lead} for each of ASKS in the block folder FOLDER that is no pipeline fault."""
    evs = [e for e in read_jsonl(os.path.join(folder, ORCH_LOG)) if "ev" in e]  # a damaged row must not stop the recovery
    found = {}
    for ask in asks:
        kind, event = cause_of(evs, ask)
        if kind != ASK_PIPELINE and event is not None:
            report = event.get("file") or NO_REPORT_FILE
            found[ask] = FIXER_REASON_CAUSE.format(ask=ask, verdict=event.get("verdict"), role=event.get("role"), cause=kind, report=report)
    return found
