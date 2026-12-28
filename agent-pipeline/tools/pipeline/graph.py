"""The Graph: decide() returns the next action (dispatch / wait / ask_main / done) from TASKS.md and orch.jsonl."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import graph_merge_fix, graph_merge_steps, pr_mode, worktree_merge
from .configuration import (
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_SKIP,
    FAIL,
    KIND_AUDIT,
    KIND_FIX_PLAN,
    LANDING_STEPS,
    LEAD_STEP_PREFIX,
    STARTED_EVENTS,
    TASKS_FILE,
    project,
    tool_cmd,
    work_branch,
)
from .graph_batch import dispatch_batch, open_manual
from .graph_batch import state as readiness_state
from .graph_batch_merge import batch_action
from .graph_legacy import batch_ladders, merge_batches, read_tasks
from .graph_retro import retro_phases
from .phases import final_phases
from .plan_files import earlier_phase_tasks_mds, is_finish_phase
from .plan_limit_rule import in_phase_dir, limit_rule_text
from .run import Run
from .steps import next_step
from .steps_fields import dispatch_kinds, step_kind
from .steps_history import history
from .steps_phase import last_verdict, run_phase, step
from .tasks import depends_problem, parse_flags, parse_tasks
from .util import paths, read_jsonl
from .worktrees import job_info, tasks_merged


def ask_all(asks) -> dict:
    """One ask_main for every blocked item of the wave, so the ladder runs once per wave, not once per task."""
    return {"action": "ask_main", "message": "\n".join(x["message"] for x in asks)}


def _task_list_problem(a, tm, tasks, evs):
    """-> ask_main dict when TASKS.md is unreadable, over the max_tasks limit or has bad `Depends:` lines, else None."""
    if msg := depends_problem(tasks):
        return {"action": "ask_main", "message": f"TASKS.md: {msg}"}
    if not tasks and os.path.exists(tm) and re.search(r"task-\d+", Path(tm).read_text(encoding="utf-8")):
        return {"action": "ask_main", "message": "TASKS.md names tasks but none parsed (bad format?)"}
    return _limit_problem(a, tasks, evs)


def _limit_problem(a, tasks, evs):
    """-> ask_main dict when more tasks than `max_tasks` have not started (started tasks do not count: a running phase can take a fix task; a fix round's tasks come on top), else None."""
    cfg = project(a.dir)
    limit = int(cfg.get("max_tasks") or 0)
    if not limit:
        return None
    began = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    waiting = [t for t in tasks if t["id"] not in began]
    kinds = dispatch_kinds(evs)
    if len(waiting) <= limit or any(e["ev"] == EV_REPORT and step_kind(e, kinds) == KIND_FIX_PLAN for e in evs):
        return None
    msg = f"TASKS.md has {len(waiting)} tasks not yet started, the limit is {limit} (max_tasks in pipeline.json): split the stage into phases (Plan.md) or two stages; {limit_rule_text(cfg, in_phase_dir(a.dir))}"
    return {"action": "ask_main", "message": msg}


def _wave_steps(a, evs, members, n):
    """The next_step of every task of one wave (dispatch ids are consecutive from n + 1)."""
    steps: list[dict] = []
    for t in members:
        # id for a dispatch from this task = next free number (one per dispatch already chosen in this wave)
        st = next_step(a, t, history(evs, t["id"]), f"a{n + 1 + sum(1 for x in steps if x['action'] == 'dispatch')}")
        if st:
            steps.append(st)
    return steps


def _wave_merge_skipped(evs, wave) -> bool:
    """True when `orch.py skip --step merge-w<N>` closed the wave's merge: no merge of that wave runs again, its late batches included."""
    return any(e["ev"] == EV_SKIP for e in history(evs, f"merge-{graph_merge_steps.wave_key(wave)}"))


def _batch_keys(evs, tid) -> list[str]:
    """Keys of the batch merges that name the task (new form: a task has no wave)."""
    return [b.key for b in batch_ladders(evs) if tid in b.members]


def _merge_skipped(evs, t) -> bool:
    """True when a skip closed the merge that covers the task: its wave's (old form) or its batch's (new form)."""
    if "wave" in t:
        return _wave_merge_skipped(evs, t["wave"])
    return any(e["ev"] == EV_SKIP for k in _batch_keys(evs, t["id"]) for e in history(evs, f"merge-{k}"))


def _merge_key_of(evs, t) -> str | None:
    """The merge key that covers the task: its wave key (old form) or its last batch key (new form); None when no batch names it."""
    if "wave" in t:
        return graph_merge_steps.wave_key(t["wave"])
    keys = _batch_keys(evs, t["id"])
    return keys[-1] if keys else None


def _unmerged_deps(a, task):
    """True when a task this one depends on still holds work the stage branch lacks (worktree mode): the dependent would start from a base without it."""
    return any(job_info(a, d, create=False) and not tasks_merged(a, [d]) for d in task.get("depends", []))


@dataclass
class WaveResult:
    """What one wave decided. ACTION: the action to return now, or None when the wave is done. Dependency mode only: OPENED = ids of tasks that stay open
    (a later wave's dependents wait on them), HELD = ids held back by an open dependency, ASKS = asks of blocked tasks, collected instead of returned."""

    action: dict | None = None
    opened: set = field(default_factory=set)
    held: set = field(default_factory=set)
    asks: list = field(default_factory=list)


def _hold(a, members, open_ids):
    """-> (members that may start, ids held): those waiting on an open task (or on unmerged work), directly or through a task held here, are held."""
    held: list = []
    held_ids: set = set()
    grew = True
    while grew:  # a held task opens its own dependents: repeat until no member joins
        grew = False
        for t in members:
            if t not in held and (set(t.get("depends", [])) & (open_ids | held_ids) or _unmerged_deps(a, t)):
                held.append(t)
                held_ids.add(t["id"])
                grew = True
    return [t for t in members if t not in held], held_ids


def _manual_gate(a, evs, members, manual, n, open_ids):
    """A wave with manual steps: the merge and later waves wait for the person; the dev tasks of this wave go on, the lead is asked once nothing else can run."""
    rest = [t for t in members if not t.get("manual")]
    res = WaveResult()
    if open_ids is not None:  # a task that waits on an open one is held here too
        res.opened = {t["id"] for t in manual}
        rest, res.held = _hold(a, rest, open_ids | res.opened)
        res.opened |= res.held
    todo = _wave_steps(a, evs, rest, n)
    ds = [x for x in todo if x["action"] == "dispatch"]
    if ds:
        res.action = {"action": "dispatch", "dispatches": ds}
        return res
    res.action = ask_all(
        [x for x in todo if x["action"] != "dispatch"]
        + [
            {"message": f"manual step {t['id']}: {t['manual']}. Do it, then run `orch.py skip --step {t['id']}` (stage {a.stage}); the wave waits for it."}
            for t in manual
        ]
    )
    return res


def _merge_tail(a, evs, members, flags, wave, n):
    """All tasks of the wave are done: merge it, refresh the index, push in PR mode. -> an action while that is open, else None."""
    if not flags["merge"]:
        return None
    key = graph_merge_steps.wave_key(wave)
    r = graph_merge_steps.merge_wave(a, evs, members, key, n) or _late_merge(a, evs, members, n) or _unmerged_ask(a, evs, members)
    if r:  # a done task the wave merge never took (added to or retried in the wave after it) is merged before the next wave starts: a later dispatch must not branch from a base missing it
        return r
    if not any(e.get("task") == f"index-{key}" for e in evs) and flags["index"]:
        graph_merge_steps.refresh_index(a, key)
    if pr_mode.pr_active(a):
        return run_phase(
            a,
            evs,
            [
                step(
                    graph_merge_steps.pr_push_id(key),
                    "script",
                    None,
                    pr_mode.cmd(a, graph_merge_fix.stage_name(a), "push"),
                    {DONE},
                    None,
                    "after the wave merge: push the stage branch",
                )
            ],
            n,
        )
    return None


def _run_wave(a, evs, tasks, flags, wave, n, open_ids=None):
    """One wave -> WaveResult (action while a task or the merge is open, None when the wave is done).
    OPEN_IDS (dependency mode, a set of open task ids; None = old rule: a stuck task stops the stage): a task that waits on an open one is held, the asks of
    blocked tasks are collected in the result instead of returned, and the wave's finished tasks are merged, so independent work goes on."""
    members = [t for t in tasks if t["wave"] == wave]
    manual = [t for t in members if t.get("manual") and not any(e["ev"] == EV_SKIP and e.get("task") == t["id"] for e in evs)]
    if manual:
        return _manual_gate(a, evs, members, manual, n, open_ids)
    members = [t for t in members if not t.get("manual")]
    res = WaveResult()
    if open_ids is not None:
        members, res.held = _hold(a, members, open_ids)
        res.opened = set(res.held)
    _wave_action(a, evs, members, flags, wave, n, open_ids, res)
    return res


def _wave_action(a, evs, members, flags, wave, n, open_ids, res):
    """Set res.action (and in dependency mode res.opened / res.asks) from the steps the wave's tasks need next."""
    steps = _wave_steps(a, evs, members, n)
    ds = [x for x in steps if x["action"] == "dispatch"]
    if ds:
        res.action = {"action": "dispatch", "dispatches": ds}
    elif steps and open_ids is not None:
        _collect_asks(a, evs, members, steps, flags, wave, n, res)
    elif steps:
        res.action = ask_all(steps)
    elif not open_ids and (
        open_ids is None or members
    ):  # in dependency mode a wave whose tasks are all held has nothing to merge; an open (blocked) earlier task holds the merge
        res.action = _merge_tail(a, evs, members, flags, wave, n)


def _collect_asks(a, evs, members, steps, flags, wave, n, res):
    """Dependency mode: keep the asks in the result, mark the waiting tasks open, merge the tasks that are finished."""
    waiting = [t for t in members if next_step(a, t, history(evs, t["id"]), "x")]
    res.opened |= {t["id"] for t in waiting}
    res.asks = steps
    res.action = (
        graph_merge_steps.partial_merge(a, evs, [t for t in members if t not in waiting], graph_merge_steps.wave_key(wave), n) if flags["merge"] else None
    )


def _done_message(tasks, flags, evs):
    kinds = dispatch_kinds(evs)
    clean = (
        "; "
        + " and ".join(
            w for w, on in (("tests", flags["test"]), ("audits", any(e["ev"] == EV_REPORT and step_kind(e, kinds) == KIND_AUDIT for e in evs))) if on
        )
        + " clean"
        if flags["test"] or flags["audit"]
        else ""
    )
    return f"all {len(tasks)} task(s) reviewed PASS" + clean


def _empty_job_removed(a, task_id, prune=True):
    """A done task with nothing left to merge (`worktree.settled_job`: empty, its content already in the stage branch, or marked merged by hand) loses its job worktree and branch here. True when removed; a refused removal keeps the task blocking. PRUNE False (a read-only caller such as `wave.py status`): nothing is removed, a settled job just counts as not blocking."""
    if not worktree_merge.settled_job(a.dir, a.stage, task_id):
        return False
    if not prune:
        return True
    try:
        worktree_merge.remove(a.dir, a.stage, task_id)
    except RuntimeError:
        return False
    return True


def _unmerged_done(a, evs, tasks, prune=True):
    """Worktree mode: a finished (not skipped, its wave's merge not skipped) task whose worktree is still there was never merged (the merge script removes it). An empty one is removed (PRUNE False: left alone), not blocking. -> task ids."""
    if not project(a.dir).get("worktrees"):
        return []
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    out = []
    for t in tasks:
        done = any(e["ev"] == EV_REPORT and e["role"] == "dev" and e["verdict"] == DONE for e in history(evs, t["id"]))
        if done and t["id"] not in skipped and not _merge_skipped(evs, t) and job_info(a, t["id"], create=False) and not _empty_job_removed(a, t["id"], prune):
            out.append(t["id"])
    return out


def unmerged_done_ids(a, evs, tasks) -> list:
    """Done tasks whose job branch is not merged into the stage branch although their wave's merge step already ran (`wave.py status` lists them; before that merge a done task is simply waiting for it). Read-only: unlike the driver's own check it never removes an empty job's worktree."""
    by_id = {t["id"]: t for t in tasks}
    return [tid for tid in _unmerged_done(a, evs, tasks, prune=False) if (k := _merge_key_of(evs, by_id[tid])) and graph_merge_steps.ladder_done(evs, k)]


def _sweep_phase(a, evs, n):
    """Stage start: the Dependabot sweep script step while it is active. -> action dict or None."""
    if not pr_mode.sweep_active(a):
        return None
    sweep = step("deps-sweep", "script", None, pr_mode.sweep_cmd(a), {DONE}, None, "stage start: merge green Dependabot PRs, fast-forward the release branch")
    return run_phase(a, evs, [sweep], n)


def _job_gone_ids(a, evs, tasks) -> set:
    """Worktree mode: started tasks whose job is settled (`worktree.settled_job`) or whose job branch is gone (merged and removed by the merge script). A settled job needs no merge but the gate, so its wave is not held open by it."""
    if not project(a.dir).get("worktrees"):
        return set()
    started = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    return {t["id"] for t in tasks if t["id"] in started and (not job_info(a, t["id"], create=False) or worktree_merge.settled_job(a.dir, a.stage, t["id"]))}


def _asks_action(batch, asks) -> dict:
    """Blocked tasks and open manual steps: the asks for the lead, naming the tasks they hold back."""
    r = ask_all(asks)
    r["message"] += f"\n(held back by them, not started: {', '.join(sorted(batch.held))})" if batch.held else ""
    return r


def _run_waves(a, evs, tasks, flags, n) -> dict | None:
    """Old-form plan without `Depends:` lines: every wave in order. Otherwise by readiness (graph_batch), a merge first. -> action or None."""
    if not any(t.get("depends") for t in tasks) and any("wave" in t for t in tasks):  # the old rule: a stuck task stops the stage
        return _wave_order(a, evs, tasks, flags, n)
    gone = _job_gone_ids(a, evs, tasks)
    if r := _legacy_tail(a, evs, tasks, flags, n):  # an old wave ladder the log left open finishes under its own ids first
        return r
    r = batch_action(a, evs, tasks, flags, readiness_state(a, evs, tasks, flags, gone), n)
    if r and r.get("action") == "dispatch":  # a batch merge step runs; ready tasks start beside it, not behind it
        merge = list(r["dispatches"])
        starts = dispatch_batch(a, evs, tasks, flags, n + len(merge), gone, hold_main=True).dispatches
        return {"action": "dispatch", "dispatches": merge + starts}
    if r and r.get("action") == "wait":  # a batch merge step is in flight; ready tasks start beside it
        starts = dispatch_batch(a, evs, tasks, flags, n, gone, hold_main=True).dispatches
        return {"action": "dispatch", "dispatches": starts} if starts else r
    return _batch_dispatch(a, evs, tasks, flags, n, gone, r)


def _wave_order(a, evs, tasks, flags, n) -> dict | None:
    """The old rule: the waves in order, and a stuck wave stops the stage. -> action or None."""
    for wave in sorted({t["wave"] for t in tasks}):
        res = _run_wave(a, evs, tasks, flags, wave, n)
        if res.action:
            return res.action
    return None


def _batch_dispatch(a, evs, tasks, flags, n, gone, held) -> dict | None:
    """Dispatch the ready tasks; else ask the lead. HELD is a batch ask the lead must settle: its merge and dependents hold, the rest go on."""
    asks: list = [held] if held else []
    batch = dispatch_batch(a, evs, tasks, flags, n, gone)
    if batch.dispatches:
        return {"action": "dispatch", "dispatches": batch.dispatches}
    merged = readiness_state(a, evs, tasks, flags, gone).merged
    asks += batch.asks + [
        {
            "message": f"{LEAD_STEP_PREFIX} manual step {t['id']}: {t['manual']}. "
            f"Do it, then run `orch.py skip --step {t['id']}` (stage {a.stage}); its dependents wait for it."
        }
        for t in open_manual(evs, tasks, merged)
    ]
    if asks:
        return _asks_action(batch, asks)
    if batch.done:
        return None
    return ask_all([{"message": f"stage {a.stage}: no task can start and a batch merge is open: see orch.jsonl"}])


def _legacy_tail(a, evs, tasks, flags, n):
    """An old wave ladder (merge-w<N>) the log opened and did not close finishes under its own ids. -> action or None."""
    for mb in merge_batches(evs, tasks):
        if mb.key != graph_merge_steps.wave_key(mb.wave) or mb.closed or graph_merge_steps.ladder_done(evs, mb.key):
            continue
        r = _merge_tail(a, evs, [t for t in tasks if t["id"] in mb.members and not t.get("manual")], flags, mb.wave, n)
        if r:
            return r
    return None


def _landing_cut(a, evs, r):
    """Once a LANDING_STEPS step is satisfied the stage is on master: a wave or task dispatch is not run against it. -> ask_main naming the held steps, else r unchanged."""
    landed = next((s for s in LANDING_STEPS if graph_merge_steps.step_satisfied(evs, s)), None)
    if landed is None or not r or r.get("action") != "dispatch":
        return r
    ids = ", ".join(d["task"] for d in r["dispatches"])
    return ask_all(
        [
            {
                "message": f"stage {a.stage} already landed (step {landed} is done): not running {ids}, the stage branch is on master. Skip each with `{tool_cmd('orch.py')} skip {a.stage} --step <id>`."
            }
        ]
    )


def _final_tasks(tm, tasks):
    """The real tasks the tests and audits look at: manual steps are done; a finish phase adds the tasks of all phases before it."""
    tasks = [t for t in tasks if not t.get("manual")]
    if is_finish_phase(tm):
        tasks = [t for md in earlier_phase_tasks_mds(tm) for t in parse_tasks(md) if not t.get("manual")] + tasks
    return tasks


def _unmerged_ask(a, evs, tasks):
    """Done tasks whose worktree branch was never merged -> ask_main dict, else None."""
    lost = _unmerged_done(a, evs, tasks)
    if not lost:  # never merge silently: the lead must see what happened and choose merge, retry or skip
        return None
    ids = ",".join(lost)
    return ask_all(
        [
            {
                "message": f"stage {a.stage}: done task(s) {ids} still have an unmerged worktree branch, so their work is not in {work_branch(project(a.dir), graph_merge_fix.stage_name(a))}. Look at why (orch.jsonl), then merge by hand with `{tool_cmd('merge_wave.py')} --dir {os.path.abspath(a.dir)} --stage {a.stage} --tasks {ids}`, or `orch.py skip --step <task>` to drop it."
            }
        ]
    )


def _unsettled_action(a, evs, tasks, n):
    """Final steps wait until every task is settled: a task that has events and still has a step open (a dispatch, e.g. a retry after its wave merged) gets that dispatch first; its ask (BLOCKED, tries used) is returned as the ask. -> action dict or None."""
    for t in tasks:
        if not any(e.get("task") == t["id"] for e in evs):  # not started yet: its wave, or the phase that owns it, decides
            continue
        st = next_step(a, t, history(evs, t["id"]), f"a{n + 1}")  # history() is empty after a retry marker: a reopened task starts again
        if st and st["action"] == "dispatch":
            return {"action": "dispatch", "dispatches": [st]}
        if st:
            return ask_all([st])
    return None


def _late_merge(a, evs, tasks, n):
    """Worktree mode: done tasks retried or added after the wave's merge pass still have a worktree branch. The script merges them (step merge-w{N}-late, a later set merge-w{N}-late-<ids>), with the same fix ladder as a wave merge. -> action dict or None (nothing left, merged, or the same set was merged already and is still there)."""
    waved = {t["id"] for t in tasks if "wave" in t}  # new form: the batches take a retried or added task (C3), no late merge
    lost = [tid for tid in _unmerged_done(a, evs, tasks) if tid in waved]
    if not lost:
        return None
    key = graph_merge_steps.wave_key(max(t["wave"] for t in tasks if t["id"] in lost))
    tag, lost = graph_merge_steps.late_batch(evs, key, lost)
    if tag is None:
        return None
    members = [t for t in tasks if t["id"] in lost]
    cmd = graph_merge_steps.merge_cmd(a, ",".join(lost))
    sid = f"merge-{key}{tag}"
    r = run_phase(a, evs, [step(sid, "script", None, cmd, {DONE, FAIL}, None, "merge the retried tasks by script")], n)
    graph_merge_steps.tag_dispatches(r, sid, lost)
    if r or last_verdict(evs, sid) != FAIL:
        return r
    return graph_merge_steps.late_failed(a, evs, members, key, n, cmd, sid, tag)


def _closing_phases(a, flags, tasks, evs, n):
    """Tests, docs, audits and the fix cycle, then the retro. -> first action dict or None."""
    for phase in final_phases(a, flags, tasks, evs):
        r = run_phase(a, evs, phase, n)
        if r:
            return r
    return retro_phases(a, evs, n) if flags["retro"] else None


def while_running(a, r: dict) -> dict:
    """done and ask_main are answers for a stage with nothing running: while a step runs the answer is wait (the asks come after it)."""
    running = Run.of(a).in_flight
    if r["action"] in ("done", "ask_main") and running:
        return {"action": "wait", "message": f"running: {', '.join(sorted(running))}; nothing new starts before they report"}
    return r


def decide(a) -> dict:
    """The next action: _decide, but done and ask_main become wait while a step runs."""
    return while_running(a, _decide(a))


def _decide(a) -> dict:
    """Waves first (dev -> reviewer per task, parallel inside a wave, merger after each wave), then tests, docs, audits and the fix cycle."""
    w, log = paths(a)
    tm = os.path.join(w, TASKS_FILE)
    tasks = read_tasks(tm)
    evs = read_jsonl(log)
    a = Run.of(a).at(orch_events=evs, wt_memo={})  # the whole log for counts that history() resets; a per-call cache of git answers (the log is the cache key)
    problem = _task_list_problem(a, tm, tasks, evs)
    if problem:
        return problem
    flags = parse_flags(tm)
    n = sum(1 for e in evs if e["ev"] == EV_DISPATCH)
    r = _sweep_phase(a, evs, n) or _landing_cut(a, evs, _run_waves(a, evs, tasks, flags, n))
    if r:
        return r
    tasks = _final_tasks(tm, tasks)
    if not tasks:
        return {"action": "done", "message": "no tasks"}
    if flags["merge"] and not is_finish_phase(tm):
        r = _landing_cut(a, evs, _late_merge(a, evs, tasks, n) or _unmerged_ask(a, evs, tasks))  # the ask stays the last fallback
        if r:
            return r
    r = _landing_cut(a, evs, _unsettled_action(a, evs, tasks, n))  # no final step while a task is still open
    if r:
        return r
    r = _closing_phases(a, flags, tasks, evs, n)
    return r or {"action": "done", "message": _done_message(tasks, flags, evs)}
