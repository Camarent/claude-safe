"""Dependency mode of the stage graph: which tasks dispatch now and which tasks count as merged, by readiness and not by wave label.

The rules are pure (graph_ready); this module only reads the event log, the job branches and the task files to feed them.
"""

from dataclasses import dataclass, field

from . import rebase_fix
from .configuration import EV_DISPATCH, EV_SKIP, MAX_PARALLEL_TASKS_DEFAULT, MAX_PARALLEL_TASKS_KEY, SCOUT, STARTED_EVENTS, WEB_TESTER, project
from .event_links import batch_covered
from .graph_legacy import batch_ladders
from .graph_merge_steps import dev_done_index, ladder_done, wave_key
from .graph_ready import GraphTask, startable
from .plan_files import task_path_modes
from .run import Run
from .steps import next_step
from .steps_history import history
from .util import paths
from .worktrees import tasks_merged


@dataclass
class Batch:
    """DISPATCHES: the steps to run now (ids consecutive from n + 1). ASKS: steps of blocked tasks. STARTED_NOW: ids of the new starts.
    HELD: ids that wait on an open task or a shared path. DONE: every task of the stage is merged."""

    dispatches: list = field(default_factory=list)
    asks: list = field(default_factory=list)
    started_now: set = field(default_factory=set)
    held: set = field(default_factory=set)
    done: bool = False
    hold_main: bool = False  # a merge batch is open: a step that works in the main checkout is not chosen now


@dataclass
class State:
    """The ids the readiness rules need, read once per decide."""

    graph: list
    skipped: set
    started: set
    passed: set
    merged: set


def open_manual(evs, tasks, merged) -> list:
    """Manual tasks no skip has closed yet whose depends are all merged (merged: the merged ids of the readiness state).

    A row with no depends is open at once.
    """
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    return [t for t in tasks if t.get("manual") and t["id"] not in skipped and all(d in merged for d in t.get("depends", []))]


def _merge_closed(evs, flags, wave) -> bool:
    """True when a step of the wave's old merge ladder is satisfied, the merge was closed by a skip, or it is not used (merge off)."""
    key = wave_key(wave)
    return not flags["merge"] or ladder_done(evs, key) or any(e["ev"] == EV_SKIP for e in history(evs, f"merge-{key}"))


def _passed(a, evs, tasks, skipped, started) -> set:
    """Skipped tasks, and started tasks with no step left: a started task with no step left has passed its review."""
    return {t["id"] for t in tasks if t["id"] in skipped or (t["id"] in started and next_step(a, t, history(evs, t["id"]), "x") is None)}


def _in_closed_batch(evs, ladders, tid) -> bool:
    """True when a closed batch names the task and covers its last dev DONE report (batch_covered).

    A task with no dev DONE report counts as covered by a batch that names it.
    """
    done = dev_done_index(evs, tid)
    return any(tid in b.members and ladder_done(evs, b.key) and (done < 0 or batch_covered(evs, b.index, done)) for b in ladders)


def _is_merged(a, t, evs, flags, gone, skipped, passed, ladders) -> bool:
    """A task counts as merged when skipped, or its job branch is gone (worktree mode), or a closed batch covers it (merge on). A task of an old wave form also counts as merged when its old wave ladder is closed. With merge off a passed task counts as merged only when worktree mode has no unmerged work left (its job branch is gone or tasks_merged)."""
    if t["id"] in skipped or t["id"] in gone:  # worktree mode: the job branch is gone once merged
        return True
    if flags["merge"]:
        return _in_closed_batch(evs, ladders, t["id"]) or ("wave" in t and _merge_closed(evs, flags, t["wave"]))
    if t["id"] not in passed:
        return False
    return not project(a.dir).get("worktrees") or tasks_merged(
        a, [t["id"]]
    )  # no merge step: a passed task still holds work in worktree mode until tasks_merged


def state(a, evs, tasks, flags, gone) -> State:
    """The readiness state of one decide: started, passed and merged task ids, and the graph of the tasks that dispatch (manual steps are not in it)."""
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    started = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    passed = _passed(a, evs, tasks, skipped, started)
    ladders = batch_ladders(evs)
    merged = {t["id"] for t in tasks if _is_merged(a, t, evs, flags, gone, skipped, passed, ladders)}
    graph = [GraphTask(t["id"], t.get("wave", 0), tuple(t.get("depends", []))) for t in tasks if not t.get("manual")]
    return State(graph, skipped, started, passed, merged)


def pending_tasks(st: State, tasks) -> list[str]:
    """Ids of the tasks that passed and are not merged yet, in task-list order: the members of the next late batch."""
    return [t["id"] for t in tasks if t["id"] in st.passed and t["id"] not in st.merged and not t.get("manual")]


def main_checkout(a, step) -> bool:
    """True when a step works in the main checkout: a web-tester or scout step, or any step of a project without worktrees."""
    return not project(a.dir).get("worktrees") or step.get("role") in (WEB_TESTER, SCOUT)


def running_dispatches(evs, in_flight) -> list[dict]:
    """The dispatch events of the in-flight ids, in log order."""
    return [e for e in evs if e["ev"] == EV_DISPATCH and e["id"] in in_flight]


def main_step_running(a, evs) -> bool:
    """True when an in-flight dispatch works in the main checkout: a new merge batch waits for it."""
    return any(main_checkout(a, e) for e in running_dispatches(evs, Run.of(a).in_flight))


def _take(batch, a, evs, task, n) -> None:
    """Next step of one task: a dispatch takes the next dispatch id, an ask is kept for the lead. A `wait` (its dispatch runs) is no ask.
    With a merge batch open, a main-checkout step is not taken."""
    st = next_step(a, task, history(evs, task["id"]), f"a{n + 1 + len(batch.dispatches)}")
    if not st or st["action"] == "wait":
        return
    if st["action"] == "dispatch":
        if not (batch.hold_main and main_checkout(a, st)):
            batch.dispatches.append(st)
    else:
        batch.asks.append(st)


def running_task_steps(evs, tasks, in_flight) -> int:
    """How many in-flight steps belong to a task (a merge step does not count against the task cap)."""
    ids = {t["id"] for t in tasks}
    return sum(1 for e in running_dispatches(evs, in_flight) if (rebase_fix.task_of(e.get("task")) or e.get("task")) in ids)


def _eligible(tasks) -> set:
    """Tasks a dispatch may name now: not manual. A manual step holds only the tasks that depend on it (through the merged state)."""
    return {t["id"] for t in tasks if not t.get("manual")}


def _continue_started(a, evs, tasks, st, batch, n) -> None:
    """Next step of every started, non-skipped, non-manual task whose dependencies are merged; a dependency added after the start holds its next step."""
    for t in tasks:
        if t["id"] in st.started and t["id"] not in st.skipped and not t.get("manual") and all(d in st.merged for d in t.get("depends", [])):
            _take(batch, a, evs, t, n)


def _new_starts(a, evs, tasks, st, eligible, batch, n, room) -> None:
    """The first dispatch of each eligible task that may start now, in task-list order, at most room of them."""
    stage_dir = paths(a)[0]
    modes = {t["id"]: task_path_modes(stage_dir, t["id"]) for t in tasks}
    by_id = {t["id"]: t for t in tasks}
    for tid in startable([g for g in st.graph if g.id in eligible], st.started, st.merged, modes, room):
        _take(batch, a, evs, by_id[tid], n)
        batch.started_now.add(tid)


def merge_open(evs) -> bool:
    """True when the last merge batch of the log has not closed its ladder yet."""
    ladders = batch_ladders(evs)
    return bool(ladders) and not ladder_done(evs, ladders[-1].key)


def dispatch_batch(a, evs, tasks, flags, n, gone, hold_main=False) -> Batch:
    """One batch: the next step of every started task, then the first dispatch of each task that may start now.
    MAX_PARALLEL_TASKS_KEY caps the task steps running at once, in flight included; the merge batch has its own slot.
    HOLD_MAIN: a merge step is being dispatched or runs now, so a main-checkout step waits even before its log entry exists."""
    st = state(a, evs, tasks, flags, gone)
    eligible = _eligible(tasks)
    batch = Batch(done=all(t["id"] in st.merged for t in tasks if not t.get("manual")), hold_main=hold_main or merge_open(evs))
    _continue_started(a, evs, tasks, st, batch, n)
    cap = int(project(a.dir).get(MAX_PARALLEL_TASKS_KEY) or MAX_PARALLEL_TASKS_DEFAULT)
    room = cap - running_task_steps(evs, tasks, Run.of(a).in_flight) - len(batch.dispatches)
    if room > 0:
        _new_starts(a, evs, tasks, st, eligible, batch, n, room)
    batch.held = {tid for tid in eligible if tid not in st.started and tid not in st.merged and tid not in batch.started_now}
    return batch
