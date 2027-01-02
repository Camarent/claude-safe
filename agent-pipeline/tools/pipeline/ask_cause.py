"""Whose work an open ask of a stopped driver is: the project's code, a decision, or the pipeline (the classes of configuration.ask_causes).

What follows from the class: last_resort.
The class comes from the stage log: the report that left the step open, its role, its verdict, the cause of its dispatch and its marks. Two claims are held
against the files: a piece that an output calls missing (_misses_own), and a fault of the plan that only a dev names (_gap_refuted).
Nothing known reads as pipeline: the fixer is there for a broken state.
"""

import re
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import NamedTuple

from . import gitx
from .classify import ENV_ERROR, INFRA_MARKERS, env_failure
from .configuration import (
    ARCHITECT,
    CAUSE_OTHER,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    DEV,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_TASK_FILES_KEY,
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
from .fix_round import since_lead_reset
from .plan_check_task import repo_of
from .plan_files import task_digests, task_paths
from .report_marks import marks
from .steps_history import history, plan_fault
from .util import read_text

_NAME_RE = re.compile(r"\w[\w./-]*")


class AskCause(NamedTuple):
    """The class of an ask and the report event it was read from (None: no report says anything)."""

    kind: str  # ASK_CODE, ASK_DECISION or ASK_PIPELINE
    event: dict | None


def _missing(text: str) -> set[str]:
    """-> the first part of the name of each piece that the lines of TEXT which env_failure knows call missing: the word behind the match, or the one before
    it when the line ends there."""
    found = set()
    for line in text.splitlines():
        if hits := list(ENV_ERROR.finditer(line)):
            after, before = _NAME_RE.findall(line[hits[-1].end() :]), _NAME_RE.findall(line[: hits[-1].start()])
            found |= {re.split(r"[./]", word)[0] for word in (after[:1] or before[-1:])}
    return found


def _misses_own(text: str, folder: str, task: str) -> bool:
    """-> True when a piece that TEXT calls missing is the project's: a folder of the repo or of a path of TASK (stage folder FOLDER) has its name, or a file of
    a kind the task changes. Such a piece is work for a dev: no repair of the environment can bring it."""
    own = [PurePosixPath(p) for p in task_paths(folder, task)] if folder else []
    if not own or not (names := _missing(text)):
        return False
    kinds = {p.suffix for p in own if p.suffix}
    files = [*own, *(PurePosixPath(p) for p in gitx.try_text(repo_of(folder), "ls-files", "-z").split("\0") if p)]
    return any(names & set(p.parts[:-1]) or (p.stem in names and p.suffix in kinds) for p in files)


def _cannot_run(event: dict, dispatch: dict, folder: str) -> bool:
    """-> True for a red step that says nothing about the code: the script crashed, or a task's checks miss a tool, a module or a permission that is not the
    project's own."""
    if str(event.get("reason") or "").startswith(SCRIPT_CRASH_REASON):
        return True
    text = read_text(event.get("file") or "")
    if cause(dispatch) not in (CAUSE_TEST_RUN, CAUSE_TASK_GATES):
        return False
    return bool(INFRA_MARKERS.search(text)) or (env_failure(text) and not _misses_own(text, folder, str(event.get("task") or "")))


def _gap_refuted(evs: list[dict], ask: str, folder: str) -> bool:
    """-> True when the architect answered a dev's word on the task file of ASK (stage folder FOLDER) and changed nothing in that file: the plan is not at fault
    then, whatever the dev says."""
    mine = [e for e in since_lead_reset(evs, ask) if e["ev"] in (EV_DISPATCH, EV_REPORT)]
    rounds = [e for e in mine if e["ev"] == EV_DISPATCH and e.get("role") == ARCHITECT]
    before = (rounds[-1].get(EVENT_TASK_FILES_KEY) or {}).get(ask) if rounds else None
    asked = plan_fault(mine)
    return bool(folder and before and asked) and (asked or {}).get("role") == DEV and task_digests(folder).get(ask) == before


def _script_kind(event: dict, dispatch: dict, folder: str) -> str:
    """The class of a script step that did not pass: the project's checks are red, or the script could not do its work."""
    step = str(event.get("task") or "")
    runs_checks = cause(dispatch) in CODE_SCRIPT_CAUSES or step.startswith(CODE_SCRIPT_STEPS)
    if event.get("verdict") == FAIL and runs_checks:
        return ASK_PIPELINE if _cannot_run(event, dispatch, folder) else ASK_CODE
    text = read_text(event.get("file") or "")
    return ASK_CODE if any(mark in text for mark in CODE_REPORT_MARKS) else ASK_PIPELINE


def _kind(event: dict, dispatch: dict, folder: str, refuted: bool) -> str | None:
    """The class of one report that did not pass; None for a dev that gives up without naming a fault of the plan: the report it answers decides, and
    without one it is the project's code. REFUTED (_gap_refuted): the fault a dev names is none, and the architect who found none says nothing more."""
    if is_unclear(event):  # no report, a stub, a killed run: nothing was said about the code
        return ASK_PIPELINE
    said = marks(event)
    if said[MARK_SPEC_CONFLICT] or said[MARK_NO_FIX]:
        return ASK_DECISION
    if said[MARK_PLAN_ERROR] or (said[MARK_PLAN_GAP] and not refuted):
        return ASK_PIPELINE
    role = str(event.get("role"))
    if role == DEV or (role == ARCHITECT and refuted):
        return None
    if role == SCRIPT:
        return _script_kind(event, dispatch, folder)
    return ASK_CODE if event.get("verdict") in CODE_VERDICTS.get(role, ()) else ASK_PIPELINE


def _not_passed(reports: list[dict]) -> Iterator[dict]:
    """The reports of REPORTS that did not pass, from the newest back to the first step that passed; a dev that is done is no such step."""
    for event in reversed(reports):
        if event.get("verdict") not in STEP_OK:
            yield event
        elif event.get("role") != DEV:
            return


def cause_of(evs: list[dict], ask: str, folder: str = "") -> AskCause:
    """The class of ASK in the stage events EVS, read since its last retry from the newest report back: a dev that is done or gives up is passed
    over, any other step that passed ends the search. A session that left no report says nothing: what an older report says is not about it. FOLDER: the
    stage folder, for what the task file and the repo say against the words of a dev or of an output; "" when there is none."""
    mine = [e for e in history(evs, ask) if e["ev"] in (EV_DISPATCH, EV_REPORT)]
    if mine and mine[-1]["ev"] == EV_DISPATCH:
        return AskCause(ASK_PIPELINE, None)
    sent = {e.get("id"): e for e in mine if e["ev"] == EV_DISPATCH}
    found = list(_not_passed([e for e in mine if e["ev"] == EV_REPORT]))
    refuted = _gap_refuted(evs, ask, folder)
    for event in found:
        kind = _kind(event, sent.get(str(event.get("id"))) or {"cause": CAUSE_OTHER}, folder, refuted)
        if kind is not None:
            return AskCause(kind, event)
    return AskCause(ASK_CODE, found[0]) if found else AskCause(ASK_PIPELINE, None)  # a dev that gave up, and no report before it says why
