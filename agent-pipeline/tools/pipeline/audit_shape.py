"""The shape of a stage's audits: whether one combined audit does for architecture and security, or a separate security audit runs.

It is decided from the size of the first round (audit_size) and written to the stage log. From the first audit that starts on it is fixed: every later round
reads it there, because the driver builds its phases again on each step, and facts such as the task files or the branch are gone after the stage landed. So no
later round gets more audits than the first. Each phase of a feature has a log of its own, so each phase with audits decides for itself."""

from dataclasses import asdict, dataclass

from .audit_batch import ARCH_AGENT, SEC_AGENT, batch_max
from .audit_sec import sec_audit_needed, sec_needed_in
from .audit_size import Size, size_of
from .configuration import EV_AUDIT_SHAPE, EV_DISPATCH, EV_SKIP, SMALL_AUDIT_LINES_KEY
from .util import append_event, paths


@dataclass(frozen=True, slots=True)
class Shape:
    """SMALL: the first round is within both limits, so one audit covers architecture and security. SEC: a separate security audit runs, never in a small
    stage. WHY: what decided it. TASKS and LINES leave out the documents, which DOC_TASKS and DOC_LINES count. A count is None when nobody made it."""

    small: bool
    sec: bool
    tasks: int | None = None
    doc_tasks: int | None = None
    max_tasks: int = 0
    lines: int | None = None
    doc_lines: int | None = None
    max_lines: int = 0
    why: str = ""


AUDIT_STEPS = ("audit-arch", "audit-sec")  # the ids of their steps begin so


def _event_shape(event: dict) -> Shape:
    return Shape(**{key: event[key] for key in Shape.__dataclass_fields__ if key in event})


def _newest(evs: list[dict]) -> Shape | None:
    return next((_event_shape(e) for e in reversed(evs) if e.get("ev") == EV_AUDIT_SHAPE), None)


def _starts(event: dict) -> bool:
    """-> True when EVENT starts an arch or sec audit, or is the owner's skip of one: the lead has decided on the audits by then too."""
    if event.get("ev") == EV_SKIP:
        return str(event.get("task")).startswith(AUDIT_STEPS)
    return event.get("ev") == EV_DISPATCH and event.get("role") in (ARCH_AGENT, SEC_AGENT)


def _fixed(evs: list[dict]) -> Shape | None:
    """-> the shape the log EVS holds for good: the newest one before the first audit that started or was skipped, or the one measured after a skip that came
    before any; None while there is none. In the log of an older version the audits that were dispatched tell it."""
    first = next((n for n, e in enumerate(evs) if _starts(e)), None)
    if first is None:
        return None
    if shape := _newest(evs[:first]) or _newest(evs):
        return shape
    roles = {e.get("role") for e in evs if e.get("ev") == EV_DISPATCH}
    sec = SEC_AGENT in roles
    return Shape(not sec, sec, why="from the audits an older version dispatched") if sec or ARCH_AGENT in roles else None


def _sec(a, cfg, audit_dir: str, size: Size) -> bool:
    """-> True when the diff of a stage that is not small needs a security audit: the one of the audited repo or of another one, or a changed instruction file,
    which steers a session with its rights."""
    return size.steers or sec_audit_needed(a, cfg, audit_dir) or any(sec_needed_in(cfg, rng.path, rng.spec) for rng in size.ranges[1:])


def _measured(a, cfg, tasks, audit_dir: str) -> Shape:
    """-> the shape by the size of the round: small only within both limits and with every line counted. What could not be counted always gets the
    separate security audit: nobody can say that its diff needs none. A stage that changes documents only has no code to go by, so there all tasks count."""
    size = size_of(a, cfg, tasks, audit_dir)
    max_tasks, max_lines = batch_max(cfg), cfg[SMALL_AUDIT_LINES_KEY]
    judged = size.tasks + (size.doc_tasks if size.doc_lines and not size.lines else 0)
    few = 0 < max_tasks >= judged
    why = [*([] if few else ["too many tasks"]), *(["too many lines"] if (size.lines or 0) > max_lines else []), *size.unknown]
    sec = bool(why) and (bool(size.unknown) or _sec(a, cfg, audit_dir, size))
    counts = (size.tasks, size.doc_tasks, max_tasks, size.lines, size.doc_lines, max_lines)
    return Shape(not why, sec, *counts, "; ".join(why) or "within both limits")


def shape_of(a, cfg, tasks, evs: list[dict], audit_dir: str) -> Shape:
    """-> the shape of the audits of stage A with TASKS. Until the first audit starts each call measures again, and a new answer adds its event to the log and
    to EVS."""
    if fixed := _fixed(evs):
        return fixed
    shape = _measured(a, cfg, tasks, audit_dir)
    if shape != _newest(evs):
        event = {"ev": EV_AUDIT_SHAPE, **asdict(shape)}
        append_event(paths(a)[1], event)
        evs.append(event)
    return shape
