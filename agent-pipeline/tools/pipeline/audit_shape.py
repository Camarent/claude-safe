"""The shape of a stage's audits: whether one combined audit does for architecture and security, or a separate security audit runs.

The rule of it: the first review of a stage never has less audit than without this module, but for one thing: a small batch has one auditor for both. An
auditor that finished is not started again for work planned later (known limit, see flow.md). Two answers
are recorded in the stage log, because the driver builds its phases again on each step and the facts go away (the cleanup after the merge deletes the task
files and the branch): whether the stage is small, and which planned tasks were counted for that. The record holds
- through the fix rounds: a task of a fix plan is never counted. In a stage that is not small, a later round that touches security still gets its audit;
- whenever the measurement is impossible: nothing starts because task files or a branch are gone;
- only for the tasks it lists: a new planned task, or a stage that is planned again (EV_PLANNED), is new work and is measured afresh.
New work is never small once an arch or sec audit of the log ran: that step stands as done, so no combined audit would judge the new work.
Each phase of a feature has a log of its own, so each phase with audits decides for itself."""

from dataclasses import asdict, dataclass, replace

from .audit_batch import ARCH_AGENT, SEC_AGENT, batch_max, has_file, is_fix, since_planned, task_key
from .audit_sec import sec_audit_needed, sec_needed_in
from .audit_size import Size, size_of
from .configuration import EV_AUDIT_SHAPE, EV_DISPATCH, EV_SKIP, SMALL_AUDIT_LINES_KEY
from .util import append_event, paths


@dataclass(frozen=True, slots=True)
class Shape:
    """SMALL: the stage is within both limits, so one audit covers architecture and security. SEC: a separate security audit runs, never in a small stage.
    WHY: what decided it. TASKS and LINES leave out the documents, which DOC_TASKS and DOC_LINES count. A count is None when nobody made it. PLANNED: the keys
    (audit_batch.task_key) of the planned tasks it holds for, documents too; None in a record that does not say."""

    small: bool
    sec: bool
    tasks: int | None = None
    doc_tasks: int | None = None
    max_tasks: int = 0
    lines: int | None = None
    doc_lines: int | None = None
    max_lines: int = 0
    why: str = ""
    planned: tuple[str, ...] | None = None


AUDIT_STEPS = ("audit-arch", "audit-sec")  # the ids of their steps begin so
LATER_SECURITY = "a later round touches security"
AUDITED = "an audit ran before this work"


def _event_shape(event: dict) -> Shape:
    values = {key: event[key] for key in Shape.__dataclass_fields__ if key in event}
    planned = values.get("planned")
    return Shape(**{**values, "planned": None if planned is None else tuple(planned)})


def _newest(evs: list[dict]) -> Shape | None:
    return next((_event_shape(e) for e in reversed(evs) if e.get("ev") == EV_AUDIT_SHAPE), None)


def _starts(event: dict) -> bool:
    """-> True when EVENT starts an arch or sec audit, or is the owner's skip of one: the lead has decided on the audits by then too."""
    if event.get("ev") == EV_SKIP:
        return str(event.get("task")).startswith(AUDIT_STEPS)
    return event.get("ev") == EV_DISPATCH and event.get("role") in (ARCH_AGENT, SEC_AGENT)


def _by_dispatches(evs: list[dict]) -> Shape | None:
    """-> the shape the audits in EVS tell, the log of a version that recorded none; None without an audit."""
    roles = {e.get("role") for e in evs if e.get("ev") == EV_DISPATCH}
    sec = SEC_AGENT in roles
    return Shape(not sec, sec, why="from the audits an older version dispatched") if sec or ARCH_AGENT in roles else None


def _sec(a, cfg, audit_dir: str, size: Size) -> bool:
    """-> True when the diff of a stage that is not small needs a security audit: the one of the audited repo or of another one, or a changed instruction file,
    which steers a session with its rights."""
    return size.steers or sec_audit_needed(a, cfg, audit_dir) or any(sec_needed_in(cfg, rng.path, rng.spec) for rng in size.ranges[1:])


def _sec_seen(cfg, size: Size) -> bool:
    """-> _sec by what the diff shows alone: one that git cannot read, or that holds nothing, says nothing."""
    return size.steers or any(sec_needed_in(cfg, rng.path, rng.spec, unread=False) for rng in size.ranges)


def _measured(a, cfg, size: Size, audit_dir: str, audited: bool) -> Shape:
    """-> the shape by SIZE: small only within both limits, with every line counted, and when no audit ran before (AUDITED). Few tasks with too many lines
    always get the separate security audit, and so does what could not be counted: nobody can say that its diff needs none. A stage that changes documents
    only has no code to go by, so there all tasks count."""
    max_tasks, max_lines = batch_max(cfg), cfg[SMALL_AUDIT_LINES_KEY]
    judged = size.tasks + (size.doc_tasks if size.doc_lines and not size.lines else 0)
    few = 0 < max_tasks >= judged
    long = (size.lines or 0) > max_lines
    why = [*([] if few else ["too many tasks"]), *(["too many lines"] if long else []), *size.unknown, *([AUDITED] if audited else [])]
    sec = bool(why) and (bool(size.unknown) or (few and long) or _sec(a, cfg, audit_dir, size))
    counts = (size.tasks, size.doc_tasks, max_tasks, size.lines, size.doc_lines, max_lines)
    return Shape(not why, sec, *counts, "; ".join(why) or "within both limits", size.planned)


def _new_work(a, tasks, known: Shape) -> bool:
    """-> True when TASKS hold a planned task that KNOWN does not list. A task without a file proves nothing. A record without a list says nothing about any
    task, so while each has its file all of them are new."""
    if known.planned is None:
        return all(has_file(a, t) for t in tasks)
    return any(has_file(a, t) and task_key(a, t) not in known.planned for t in tasks if not is_fix(a, t))


def _next(a, cfg, tasks, evs: list[dict], audit_dir: str, known: Shape, audited: bool) -> Shape:
    """-> the shape after KNOWN, the record of the log EVS: KNOWN itself when it still holds (see the top of the file). AUDITED: an audit ran before EVS."""
    if not any(has_file(a, t) for t in tasks):
        return known
    started, new = any(map(_starts, evs)), _new_work(a, tasks, known)
    if started and not new and (known.small or known.sec):
        return known
    size = size_of(a, cfg, tasks, audit_dir, known.planned)
    if size.gone and (not new or known.planned is None):
        return known
    if not started:
        return _measured(a, cfg, size, audit_dir, audited)
    if new:
        now = _measured(a, cfg, size, audit_dir, audited=True)
        return replace(now, sec=now.sec or known.sec)  # an audit that ran stays, with the findings it has open
    return replace(known, sec=True, why=f"{known.why}; {LATER_SECURITY}") if _sec_seen(cfg, size) else known


def shape_of(a, cfg, tasks, evs: list[dict], audit_dir: str) -> Shape:
    """-> the shape of the audits of stage A with TASKS. An answer that is not the one of the log EVS adds its event to both."""
    mine = since_planned(evs)
    audited = any(map(_starts, evs[: len(evs) - len(mine)]))
    if known := _newest(mine) or _by_dispatches(mine):
        shape = _next(a, cfg, tasks, mine, audit_dir, known, audited)
    else:
        shape = _measured(a, cfg, size_of(a, cfg, tasks, audit_dir), audit_dir, audited)
    if shape != known:
        event = {"ev": EV_AUDIT_SHAPE, **asdict(shape)}
        append_event(paths(a)[1], event)
        evs.append(event)
    return shape
