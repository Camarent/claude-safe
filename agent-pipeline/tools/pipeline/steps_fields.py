"""Session fields read from a task's report and task file: the ESCALATE reason and the task Type header (pure readers, moved out of steps.py)."""

import os
import re

from .configuration import (
    ARCHITECT,
    AUDIT_ESCALATE_SUFFIX,
    AUDIT_STEP_PREFIX,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_ASKED_KEY,
    EVENT_KIND_KEY,
    EVENT_KINDS,
    EVENT_KNOWN_KEY,
    EVENT_SINCE_KEY,
    EVENT_TASK_FILES_KEY,
    FIX_PLAN,
    KIND_AUDIT,
    KIND_FIX_PLAN,
    KIND_MERGE,
    KIND_OTHER,
    MERGE_BATCH_STEP_PREFIX,
    WORK_DIR,
)
from .configuration.event_causes import EVENT_FINDINGS_ONLY_KEY
from .configuration.exam_batches import EXAM_LOOKS_KEY
from .configuration.handoff import HANDOFF_ASKED_KEY
from .plan_files import plan_digest, task_digests, task_type
from .task_text import mark_fix_origin, task_ids
from .util import read_text, work_path

ESCALATE_COLON_RE = re.compile(r"^\s*(?:VERDICT:\s*)?ESCALATE:[ \t]*(.*)$", re.MULTILINE)  # `ESCALATE: <reason>`, text after the colon
ESCALATE_BARE_RE = re.compile(r"^\s*VERDICT:[ \t]*ESCALATE[ \t]*(.*)$", re.MULTILINE)  # the verdict line alone; its reason is on the next line
MD_SUFFIX = ".md"
# the dispatch fields that say what a brief asked of its session
ASKED_KEYS = (EVENT_ASKED_KEY, EVENT_FINDINGS_ONLY_KEY, EVENT_SINCE_KEY, HANDOFF_ASKED_KEY, EXAM_LOOKS_KEY)
TYPE_HEADER_RE = re.compile(r"(?im)^(?:Type|Kind):")  # the Type header a task file may carry (plan_files.task_type reads its value)


def escalate_reason(text) -> str:
    """-> the first line after the ESCALATE line of a report: the text after its colon, else the next non-empty line; "" when there is no ESCALATE line."""
    text = text or ""
    m = ESCALATE_COLON_RE.search(text) or ESCALATE_BARE_RE.search(text)
    if not m:
        return ""
    lines = [m[1], *text[m.end() :].splitlines()]
    return next((x.strip() for x in lines if x.strip()), "")


def task_type_field(d, stage, tid) -> str:
    """-> the Type header of task TID's task file ("" when the file or the header is absent; plan_files.task_type gives `code` for no header)."""
    text = read_text(work_path(os.path.join(d, WORK_DIR, stage), tid + ".md"))
    return task_type(text) if TYPE_HEADER_RE.search(text) else ""


def kind_of_task(task_id) -> str:
    """-> the kind of a step from its id: fix-plan, audit or merge by prefix, else other; None or "" is other."""
    tid = str(task_id or "")
    if tid.startswith(FIX_PLAN):
        return KIND_FIX_PLAN
    if tid.startswith(AUDIT_STEP_PREFIX):
        return KIND_AUDIT
    if tid.startswith(MERGE_BATCH_STEP_PREFIX):
        return KIND_MERGE
    return KIND_OTHER


def audit_report_name(task: str | None) -> str | None:
    """-> the report file name of audit step TASK (`audit-sec-2` -> audit-sec-2.md; the Opus rerun `audit-arch-opus` writes the first pass file audit-arch.md),
    or None for a step that is no audit."""
    if task is None or kind_of_task(task) != KIND_AUDIT:
        return None
    return task.removesuffix(AUDIT_ESCALATE_SUFFIX) + MD_SUFFIX


def dispatch_kinds(evs) -> dict:
    """-> {dispatch id: kind} for the dispatch events whose `kind` field is a listed kind (EVENT_KINDS); other events are left out."""
    return {e.get("id"): e[EVENT_KIND_KEY] for e in evs if e.get("ev") == EV_DISPATCH and e.get(EVENT_KIND_KEY) in EVENT_KINDS}


def fix_plan_known(evs, stage_dir) -> list:
    """-> the known task ids a fix-plan architect dispatch carries: the first `known` of a fix-plan dispatch that has no fix-plan report after it (a killed round), else the task ids of STAGE_DIR now."""
    kinds = dispatch_kinds(evs)
    carried = None
    for e in evs:
        if step_kind(e, kinds) != KIND_FIX_PLAN:
            continue
        if e.get("ev") == EV_REPORT:
            carried = None
        elif e.get("ev") == EV_DISPATCH and carried is None and e.get(EVENT_KNOWN_KEY) is not None:
            carried = e[EVENT_KNOWN_KEY]
    return list(carried) if carried is not None else task_ids(stage_dir)


def step_kind(e, kinds=None) -> str:
    """-> the kind of event E: its `kind` field when listed, else the kind of its dispatch (KINDS from dispatch_kinds) when E is a report, else kind_of_task of its task (its id when it has no task)."""
    field = e.get(EVENT_KIND_KEY)
    if field in EVENT_KINDS:
        return field
    if e.get("ev") == EV_REPORT and kinds and e.get("id") in kinds:
        return kinds[e["id"]]
    return kind_of_task(e.get("task") or e.get("id"))


def fix_round_fields(w, evs, d) -> dict:
    """-> the event fields of dispatch D of stage folder W: a fix-plan architect round carries its plan digest
    and its known task ids (EVENT_KNOWN_KEY); a round on one task file (steps_dispatch.plan_fix) carries the digest of every task file (EVENT_TASK_FILES_KEY).
    Any dispatch carries what its brief asked the session to answer (ASKED_KEYS)."""
    asked = {key: d[key] for key in ASKED_KEYS if key in d}
    if d["role"] != ARCHITECT:
        return asked
    if step_kind(d) != KIND_FIX_PLAN:
        return {EVENT_TASK_FILES_KEY: task_digests(w), **asked}
    return {"plan": plan_digest(w), EVENT_KNOWN_KEY: fix_plan_known(evs, w), **asked}


def mark_round_origin(w, d) -> None:
    """A fix-plan round's dispatch D (of stage folder W) with a known list marks the task files it added with the Origin header; any other dispatch writes nothing."""
    if EVENT_KNOWN_KEY in d and step_kind(d) == KIND_FIX_PLAN:
        mark_fix_origin(w, d[EVENT_KNOWN_KEY])
