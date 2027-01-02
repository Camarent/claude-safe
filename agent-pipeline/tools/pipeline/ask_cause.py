"""Whose work an open ask of a stopped driver is: the project's code, a decision, or the pipeline (the classes of configuration.ask_causes).

What follows from the class: last_resort.
The class comes from the stage log alone: the report that left the step open, its role, its verdict, the cause of its dispatch and its marks.
Nothing known reads as pipeline: the fixer is there for a broken state.
"""

from collections.abc import Iterator
from typing import NamedTuple

from .classify import INFRA_MARKERS, env_failure
from .configuration import (
    CAUSE_OTHER,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    DEV,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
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
)
from .configuration.status_marks import MARK_NO_FIX, MARK_PLAN_ERROR, MARK_PLAN_GAP, MARK_SPEC_CONFLICT
from .configuration.step_texts import SCRIPT_CRASH_REASON
from .event_cause import cause, is_unclear
from .report_marks import marks
from .steps_history import history
from .util import read_text


class AskCause(NamedTuple):
    """The class of an ask and the report event it was read from (None: no report says anything)."""

    kind: str  # ASK_CODE, ASK_DECISION or ASK_PIPELINE
    event: dict | None


def _cannot_run(event: dict, dispatch: dict) -> bool:
    """-> True for a red step that says nothing about the code: the script crashed, or a task's checks miss a tool, a module or a permission."""
    if str(event.get("reason") or "").startswith(SCRIPT_CRASH_REASON):
        return True
    text = read_text(event.get("file") or "")
    return cause(dispatch) in (CAUSE_TEST_RUN, CAUSE_TASK_GATES) and bool(env_failure(text) or INFRA_MARKERS.search(text))


def _script_kind(event: dict, dispatch: dict) -> str:
    """The class of a script step that did not pass: the project's checks are red, or the script could not do its work."""
    step = str(event.get("task") or "")
    runs_checks = cause(dispatch) in CODE_SCRIPT_CAUSES or step.startswith(CODE_SCRIPT_STEPS)
    if event.get("verdict") == FAIL and runs_checks:
        return ASK_PIPELINE if _cannot_run(event, dispatch) else ASK_CODE
    text = read_text(event.get("file") or "")
    return ASK_CODE if any(mark in text for mark in CODE_REPORT_MARKS) else ASK_PIPELINE


def _kind(event: dict, dispatch: dict) -> str | None:
    """The class of one report that did not pass; None for a dev that gives up without naming a fault of the plan: the report it answers decides, and
    without one it is the project's code."""
    if is_unclear(event):  # no report, a stub, a killed run: nothing was said about the code
        return ASK_PIPELINE
    said = marks(event)
    if said[MARK_SPEC_CONFLICT] or said[MARK_NO_FIX]:
        return ASK_DECISION
    if said[MARK_PLAN_ERROR] or said[MARK_PLAN_GAP]:
        return ASK_PIPELINE
    role = str(event.get("role"))
    if role == DEV:
        return None
    if role == SCRIPT:
        return _script_kind(event, dispatch)
    return ASK_CODE if event.get("verdict") in CODE_VERDICTS.get(role, ()) else ASK_PIPELINE


def _not_passed(reports: list[dict]) -> Iterator[dict]:
    """The reports of REPORTS that did not pass, from the newest back to the first step that passed; a dev that is done is no such step."""
    for event in reversed(reports):
        if event.get("verdict") not in STEP_OK:
            yield event
        elif event.get("role") != DEV:
            return


def cause_of(evs: list[dict], ask: str) -> AskCause:
    """The class of ASK in the stage events EVS, read since its last retry from the newest report back: a dev that is done or gives up is passed
    over, any other step that passed ends the search. A session that left no report says nothing: what an older report says is not about it."""
    mine = [e for e in history(evs, ask) if e["ev"] in (EV_DISPATCH, EV_REPORT)]
    if mine and mine[-1]["ev"] == EV_DISPATCH:
        return AskCause(ASK_PIPELINE, None)
    sent = {e.get("id"): e for e in mine if e["ev"] == EV_DISPATCH}
    found = list(_not_passed([e for e in mine if e["ev"] == EV_REPORT]))
    for event in found:
        kind = _kind(event, sent.get(str(event.get("id"))) or {"cause": CAUSE_OTHER})
        if kind is not None:
            return AskCause(kind, event)
    return AskCause(ASK_CODE, found[0]) if found else AskCause(ASK_PIPELINE, None)  # a dev that gave up, and no report before it says why
