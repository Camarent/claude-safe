"""Dependency mode of the stage graph: which wave merges may run and which tasks dispatch now, by readiness and not by wave label.

The rules are pure (graph_ready); this module only reads the event log, the job branches and the task files to feed them.
"""

from dataclasses import dataclass, field

from .configuration import EV_SKIP, MAX_PARALLEL_TASKS_DEFAULT, MAX_PARALLEL_TASKS_KEY, STARTED_EVENTS, project
from .graph_merge_steps import ladder_done, wave_key
from .graph_ready import GraphTask, mergeable, startable
from .plan_files import task_path_modes
from .steps import next_step
from .steps_history import history
from .util import paths
from .worktrees import tasks_merged


@dataclass
class Batch:
    """DISPATCHES: the steps to run now (ids consecutive from n + 1). ASKS: steps of blocked tasks. STARTED_NOW: ids of the new starts.
    HELD: ids that wait on an open task or a shared path. DONE: every wave merge is closed."""

    dispatches: list = field(default_factory=list)
    asks: list = field(default_factory=list)
    started_now: set = field(default_factory=set)
    held: set = field(default_factory=set)
    done: bool = False


@dataclass
class _State:
    """The ids the readiness rules need, read once per decide."""

    graph: list
    skipped: set
    started: set
    passed: set
    merged: set
    gate: int | None  # lowest wave with an open manual step: that wave and later ones hold


def open_manual(evs, tasks) -> list:
    """Manual tasks no skip has closed yet."""
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    return [t for t in tasks if t.get("manual") and t["id"] not in skipped]


def _merge_closed(evs, flags, wave) -> bool:
    """True when a step of the wave's merge ladder is satisfied, the merge was closed by a skip, or it is not used (merge off)."""
    key = wave_key(wave)
    return not flags["merge"] or ladder_done(evs, key) or any(e["ev"] == EV_SKIP for e in history(evs, f"merge-{key}"))


def _passed(a, evs, tasks, skipped, started) -> set:
    """Skipped tasks, and started tasks with no step left: a started task with no step left has passed its review."""
    return {t["id"] for t in tasks if t["id"] in skipped or (t["id"] in started and next_step(a, t, history(evs, t["id"]), "x") is None)}


def _is_merged(a, t, evs, flags, gone, skipped, passed) -> bool:
    """A task counts as merged when skipped, or its job branch is gone (worktree mode), and then its wave merge is closed (merge on). With merge off a passed task counts as merged only when worktree mode has no unmerged work left (its job branch is gone or tasks_merged)."""
    if t["id"] in skipped or t["id"] in gone:  # worktree mode: the job branch is gone once merged
        return True
    if flags["merge"]:
        return _merge_closed(evs, flags, t["wave"])
    if t["id"] not in passed:
        return False
    return not project(a.dir).get("worktrees") or tasks_merged(
        a, [t["id"]]
    )  # no merge step: a passed task still holds work in worktree mode until tasks_merged


def _state(a, evs, tasks, flags, gone) -> _State:
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    started = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    passed = _passed(a, evs, tasks, skipped, started)
    merged = {t["id"] for t in tasks if _is_merged(a, t, evs, flags, gone, skipped, passed)}
    manual = open_manual(evs, tasks)
    gate = min((t["wave"] for t in manual), default=None)
    graph = [GraphTask(t["id"], t["wave"], tuple(t.get("depends", []))) for t in tasks if not t.get("manual")]
    return _State(graph, skipped, started, passed, merged, gate)


def merge_waves(a, evs, tasks, flags, gone) -> list:
    """Waves whose members have all passed and whose merge may run now, in wave order; waves at or after an open manual step are not listed."""
    if not flags["merge"]:
        return []
    st = _state(a, evs, tasks, flags, gone)
    out = []
    for wave in sorted({t["wave"] for t in tasks}):
        if st.gate is not None and wave >= st.gate:
            break
        members = [g for g in st.graph if g.wave == wave]
        if members and mergeable(members, st.passed, st.merged):
            out.append(wave)
    return out


def _take(batch, a, evs, task, n) -> None:
    """Next step of one task: a dispatch takes the next dispatch id, an ask is kept for the lead."""
    st = next_step(a, task, history(evs, task["id"]), f"a{n + 1 + len(batch.dispatches)}")
    if st and st["action"] == "dispatch":
        batch.dispatches.append(st)
    elif st:
        batch.asks.append(st)


def _eligible(tasks, st) -> set:
    """Tasks a dispatch may name now: not manual, and not at or after an open manual step's wave."""
    return {t["id"] for t in tasks if not t.get("manual") and (st.gate is None or t["wave"] <= st.gate)}


def _continue_started(a, evs, tasks, st, batch, n) -> None:
    """The next step of every started task that is neither skipped nor manual."""
    for t in tasks:
        if t["id"] in st.started and t["id"] not in st.skipped and not t.get("manual"):
            _take(batch, a, evs, t, n)


def _new_starts(a, evs, tasks, st, eligible, batch, n, room) -> None:
    """The first dispatch of each eligible task that may start now, at most room of them."""
    stage_dir = paths(a)[0]
    modes = {t["id"]: task_path_modes(stage_dir, t["id"]) for t in tasks}
    by_id = {t["id"]: t for t in tasks}
    for tid in startable([g for g in st.graph if g.id in eligible], st.started, st.merged, modes, room):
        _take(batch, a, evs, by_id[tid], n)
        batch.started_now.add(tid)


def dispatch_batch(a, evs, tasks, flags, n, gone) -> Batch:
    """One batch: the next step of every started task, then the first dispatch of each task that may start now, capped by MAX_PARALLEL_TASKS_KEY (the cap limits new starts only)."""
    st = _state(a, evs, tasks, flags, gone)
    eligible = _eligible(tasks, st)
    # a wave whose tasks are all manual has no merge to wait for: its manual steps gate the stage (asks), not its merge
    batch = Batch(done=all(_merge_closed(evs, flags, w) for w in {t["wave"] for t in tasks if not t.get("manual")}))
    _continue_started(a, evs, tasks, st, batch, n)
    cap = int(project(a.dir).get(MAX_PARALLEL_TASKS_KEY) or MAX_PARALLEL_TASKS_DEFAULT)
    room = cap - len(batch.dispatches)
    if room > 0:
        _new_starts(a, evs, tasks, st, eligible, batch, n, room)
    batch.held = {tid for tid in eligible if tid not in st.started and tid not in st.merged and tid not in batch.started_now}
    return batch
