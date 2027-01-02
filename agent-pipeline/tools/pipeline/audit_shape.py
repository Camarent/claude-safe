"""The shape of a stage's audits: whether one combined audit does for architecture and security, or a separate security audit runs.

It is decided once, from the tasks and the changed lines of the first round, and written to the stage log. Every later round reads it there: the driver builds
its phases again on each step, and facts such as the task files or the branch are gone after the stage landed. So no later round gets more audits than the
first. Each phase of a feature has a log of its own, so each phase with audits decides for itself."""

import os
from dataclasses import asdict, dataclass

from .audit_batch import ARCH_AGENT, SEC_AGENT, batch_max, counted_tasks
from .audit_format import stage_range
from .audit_sec import sec_audit_needed
from .configuration import EV_AUDIT_SHAPE, EV_DISPATCH, SMALL_AUDIT_LINES_KEY
from .exam_tasks import is_document, task_patches
from .plan_files import paths_in
from .review_size import line_counts
from .util import append_event, paths, read_text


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


def _recorded(evs: list[dict]) -> Shape | None:
    """-> the shape the log EVS holds; None without one. In the log of an older version the audits that were dispatched tell it."""
    if event := next((e for e in evs if e.get("ev") == EV_AUDIT_SHAPE), None):
        return Shape(**{key: event[key] for key in Shape.__dataclass_fields__ if key in event})
    ran = {e.get("role") for e in evs if e.get("ev") == EV_DISPATCH}
    if ran.isdisjoint((ARCH_AGENT, SEC_AGENT)):
        return None
    return Shape(SEC_AGENT not in ran, SEC_AGENT in ran, why="from the audits an older version dispatched")


def _only_documents(a, cfg, tid: str) -> bool:
    """-> True when every file of task TID is a document: those of its stored patch, without one its predicted paths. With neither it counts as code."""
    folder = paths(a)[0]
    names = [p.name for p in task_patches(a, cfg, folder, tid)] or paths_in(read_text(os.path.join(folder, f"{tid}.md")))
    return bool(names) and all(is_document(cfg, name) for name in names)


def _lines(a, cfg, audit_dir: str) -> tuple[int | None, int | None]:
    """-> the changed lines of the stage's range in AUDIT_DIR: (not in documents, in documents); None for both when git cannot read the range."""
    rng = stage_range(a, cfg, audit_dir)
    if not rng.files:
        return None, None
    rows = line_counts(a.dir, audit_dir, f"{rng.base}...{rng.head}")
    docs = sum(n for path, n in rows.items() if is_document(cfg, path))
    return sum(rows.values()) - docs, docs


def _measured(a, cfg, tasks, audit_dir: str) -> Shape:
    """-> the shape by the counted ones of TASKS and the changed lines, both without documents: these audits judge code. Lines git cannot read leave it to the
    tasks. A stage that changes documents only has no code to go by, so there all tasks count."""
    counted = counted_tasks(a, tasks)
    doc_tasks = sum(_only_documents(a, cfg, str(t.get("id", ""))) for t in counted)
    lines, doc_lines = _lines(a, cfg, audit_dir)
    code_tasks, max_tasks, max_lines = len(counted) - doc_tasks, batch_max(cfg), int(cfg[SMALL_AUDIT_LINES_KEY])
    judged = len(counted) if doc_lines and not lines else code_tasks
    few, short = 0 < max_tasks >= judged, (lines or 0) <= max_lines
    small = few and short
    why = "within both limits" if small else "too many tasks" if short else "too many lines" if few else "too many tasks and lines"
    return Shape(small, not small and sec_audit_needed(a, cfg, audit_dir), code_tasks, doc_tasks, max_tasks, lines, doc_lines, max_lines, why)


def shape_of(a, cfg, tasks, evs: list[dict], audit_dir: str) -> Shape:
    """-> the shape of the audits of stage A with TASKS. The first call decides it and adds its event to the log and to EVS."""
    if known := _recorded(evs):
        return known
    shape = _measured(a, cfg, tasks, audit_dir)
    event = {"ev": EV_AUDIT_SHAPE, **asdict(shape)}
    append_event(paths(a)[1], event)
    evs.append(event)
    return shape
