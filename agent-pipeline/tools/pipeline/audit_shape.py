"""The shape of a stage's audits: whether one combined audit does for architecture and security, or a separate security audit runs.

It is decided once, from the changed lines of the first round, and written to the stage log. Every later round reads it there: the driver builds its phases
again on each step, and facts such as the task files or the branch are gone after the stage landed. So no later round gets more audits than the first."""

import os
from dataclasses import asdict, dataclass

from .audit_batch import ARCH_AGENT, SEC_AGENT
from .audit_format import StageRange, stage_range
from .audit_sec import sec_audit_needed
from .configuration import EV_AUDIT_SHAPE, EV_DISPATCH, SMALL_AUDIT_LINES_KEY, repo_dir
from .exam_tasks import feature_tasks
from .review_size import changed_lines
from .util import append_event, paths


@dataclass(frozen=True, slots=True)
class Shape:
    """SMALL: the first round is at most the limit, so one audit covers architecture and security. SEC: a separate security audit runs,
    never in a small stage. WHY: what decided it. LINES is None when nobody counted them."""

    small: bool
    sec: bool
    lines: int | None = None
    limit: int = 0
    why: str = ""


def _recorded(evs: list[dict]) -> Shape | None:
    """-> the shape the log EVS holds; None without one. In the log of an older version the audits that were dispatched tell it."""
    if event := next((e for e in evs if e.get("ev") == EV_AUDIT_SHAPE), None):
        return Shape(**{key: event[key] for key in Shape.__dataclass_fields__ if key in event})
    ran = {e.get("role") for e in evs if e.get("ev") == EV_DISPATCH}
    if ran.isdisjoint((ARCH_AGENT, SEC_AGENT)):
        return None
    return Shape(SEC_AGENT not in ran, SEC_AGENT in ran, why="from the audits an older version dispatched")


def _elsewhere(a, cfg) -> bool:
    """-> True when a task changed another repo than the one the audits read: its lines are not counted there."""
    own = os.path.relpath(os.path.abspath(repo_dir(a.dir, cfg)), os.path.abspath(a.dir))
    here = "" if own == os.curdir else own
    return any(p.repo != here for t in feature_tasks(a, cfg) for p in t.patches)


def _measured(a, cfg, audit_dir: str, rng: StageRange) -> Shape:
    """-> the shape by the changed lines of the range RNG of AUDIT_DIR. What cannot be counted is not small."""
    limit = int(cfg[SMALL_AUDIT_LINES_KEY])
    spec = f"{rng.base}...{rng.head}"
    lines = changed_lines(a.dir, audit_dir, spec) if limit and rng.files else None
    if not lines or lines > limit or _elsewhere(a, cfg):
        why = "the combined audit is off" if not limit else "not counted" if not lines else "over the limit" if lines > limit else "a second repo changed"
        return Shape(False, sec_audit_needed(a, cfg, audit_dir), lines, limit, why)
    return Shape(True, False, lines, limit, "within the limit")


def shape_of(a, cfg, evs: list[dict], audit_dir: str) -> Shape:
    """-> the shape of stage A's audits. The first call decides it and adds its event to the log and to EVS."""
    if known := _recorded(evs):
        return known
    shape = _measured(a, cfg, audit_dir, stage_range(a, cfg, audit_dir))
    event = {"ev": EV_AUDIT_SHAPE, **asdict(shape)}
    append_event(paths(a)[1], event)
    evs.append(event)
    return shape
