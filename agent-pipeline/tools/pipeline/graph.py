"""The Graph: decide() returns the next action (dispatch / wait / ask_main / done) from TASKS.md and orch.jsonl."""

import os

from . import dev_rung, graph_merge_fix, graph_merge_steps, pr_mode, webskip, worktree_merge
from .ask_cause import cause_of
from .briefs import ENV_DRY_NO_CCN
from .configuration import (
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_SKIP,
    KIND_AUDIT,
    LANDING_STEPS,
    LEAD_STEP_PREFIX,
    MASTER_BRANCH_NAME,
    STARTED_EVENTS,
    TASK_FOLDER_KEY,
    TASKS_FILE,
    project,
    tool_cmd,
    work_branch,
)
from .configuration.ask_causes import ASK_CODE
from .configuration.exam_fixes import EXAM_LAST_PLAN, GIVEN_UP_NOTE
from .fix_round import held_tasks, round_tasks
from .graph_batch import dispatch_batch, open_manual
from .graph_batch import state as readiness_state
from .graph_batch_merge import batch_action
from .graph_problems import task_list_problem
from .graph_retro import retro_phases
from .phases import final_phases
from .plan_files import earlier_phase_tasks_mds, is_finish_phase
from .run import Run
from .steps import next_step
from .steps_fields import dispatch_kinds, step_kind
from .steps_history import history
from .steps_phase import run_phase, step
from .tasks import parse_flags, parse_tasks
from .util import append_event, paths, read_jsonl
from .worktrees import job_info


def ask_all(asks) -> dict:
    """One ask_main for every blocked item, so the ladder runs once, not once per task."""
    return {"action": "ask_main", "message": "\n".join(x["message"] for x in asks)}


def _batch_keys(evs, tid) -> list[str]:
    """Keys of the batch merges that name the task."""
    return [b.key for b in graph_merge_steps.batch_ladders(evs) if tid in b.members]


def _merge_skipped(evs, tid) -> bool:
    """True when a skip closed a batch merge that covers the task."""
    return any(e["ev"] == EV_SKIP for k in _batch_keys(evs, tid) for e in history(evs, f"merge-{k}"))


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
    return "\n".join([f"all {len(tasks)} task(s) reviewed PASS" + clean, *webskip.unmet_lines(evs)])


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
    """Worktree mode: a finished (not skipped, its batch's merge not skipped) task whose worktree is still there was never merged (the merge script removes it). An empty one is removed (PRUNE False: left alone), not blocking. -> task ids."""
    if not project(a.dir).get("worktrees"):
        return []
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    out = []
    for t in tasks:
        done = any(e["ev"] == EV_REPORT and e["role"] == "dev" and e["verdict"] == DONE for e in history(evs, t["id"]))
        if (
            done
            and t["id"] not in skipped
            and not _merge_skipped(evs, t["id"])
            and job_info(a, t["id"], create=False)
            and not _empty_job_removed(a, t["id"], prune)
        ):
            out.append(t["id"])
    return out


def unmerged_done_ids(a, evs, tasks) -> list:
    """Done tasks whose job branch is not merged into the stage branch although their batch's merge step already ran (`wave.py status` lists them; before that merge a done task is simply waiting for it). Read-only: unlike the driver's own check it never removes an empty job's worktree."""
    last_key = {tid: keys[-1] for tid in _unmerged_done(a, evs, tasks, prune=False) if (keys := _batch_keys(evs, tid))}
    return [tid for tid, key in last_key.items() if graph_merge_steps.ladder_done(evs, key)]


def _sweep_phase(a, evs, n):
    """Stage start: the Dependabot sweep script step while it is active. -> action dict or None."""
    if not pr_mode.sweep_active(a):
        return None
    sweep = step("deps-sweep", "script", None, pr_mode.sweep_cmd(a), {DONE}, None, "stage start: merge green Dependabot PRs, fast-forward the release branch")
    return run_phase(a, evs, [sweep], n)


def _job_gone_ids(a, evs, tasks) -> set:
    """Worktree mode: started tasks whose job is settled (`worktree.settled_job`) or whose job branch is gone (merged and removed by the merge script). A settled job needs no merge but the gate, so its batch is not held open by it."""
    if not project(a.dir).get("worktrees"):
        return set()
    started = {e.get("task") for e in evs if e.get("ev") in STARTED_EVENTS}
    return {t["id"] for t in tasks if t["id"] in started and (not job_info(a, t["id"], create=False) or worktree_merge.settled_job(a.dir, a.stage, t["id"]))}


def _asks_action(batch, asks) -> dict:
    """Blocked tasks and open manual steps: the asks for the lead, naming the tasks they hold back."""
    r = ask_all(asks)
    r["message"] += f"\n(held back by them, not started: {', '.join(sorted(batch.held))})" if batch.held else ""
    return r


def _run_tasks(a, evs, tasks, flags, n) -> dict | None:
    """The tasks by readiness (graph_batch), a merge first. -> action or None."""
    dry_merge = flags["merge"] and os.environ.get(ENV_DRY_NO_CCN)  # a dry walk creates no job: its batch closes by the merge step, as in a real run
    gone = set() if dry_merge else _job_gone_ids(a, evs, tasks)
    r = batch_action(a, evs, tasks, flags, readiness_state(a, evs, tasks, flags, gone), n)
    if r and r.get("action") == "dispatch":  # a batch merge step runs; ready tasks start beside it, not behind it
        merge = list(r["dispatches"])
        starts = dispatch_batch(a, evs, tasks, flags, n + len(merge), gone, hold_main=True).dispatches
        return {"action": "dispatch", "dispatches": merge + starts}
    if r and r.get("action") == "wait":  # a batch merge step is in flight; ready tasks start beside it
        starts = dispatch_batch(a, evs, tasks, flags, n, gone, hold_main=True).dispatches
        return {"action": "dispatch", "dispatches": starts} if starts else r
    return _batch_dispatch(a, evs, tasks, flags, n, gone, r)


def _give_up_last_round(a, evs, tasks) -> bool:
    """A fix task of the examiners' extra round whose dev steps ended in a red report is skipped: its work is never merged, and the proof script decides on the
    branch as it is (exam_last). True when one was. A fault of the pipeline still goes to the lead."""
    mine, given = set(round_tasks(evs, EXAM_LAST_PLAN, [t["id"] for t in tasks])), []
    for t in (t for t in tasks if t["id"] in mine):
        st = next_step(a, t, history(evs, t["id"]), "x")
        kind, event = cause_of(evs, t["id"], paths(a)[0])
        if dev_rung.stops(a, t["id"], evs, st) and kind == ASK_CODE and event:
            note = GIVEN_UP_NOTE.format(task=t["id"], verdict=event["verdict"], role=event["role"])
            given.append({"ev": EV_SKIP, "task": t["id"], "note": note})
    for event in given:
        append_event(paths(a)[1], event)
        evs.append(event)
    return bool(given)


def _batch_dispatch(a, evs, tasks, flags, n, gone, held) -> dict | None:
    """Dispatch the ready tasks; else ask the lead. HELD is a batch ask the lead must settle: its merge and dependents hold, the rest go on."""
    asks: list = [held] if held else []
    batch = dispatch_batch(a, evs, tasks, flags, n, gone)
    if batch.dispatches:
        return {"action": "dispatch", "dispatches": batch.dispatches}
    if batch.asks and _give_up_last_round(a, evs, tasks):
        return _batch_dispatch(a, evs, tasks, flags, n, gone, held)
    merged = readiness_state(a, evs, tasks, flags, gone).merged
    asks += batch.asks + [
        {
            "message": f"{LEAD_STEP_PREFIX} {t['id']}: {t['manual']}. "
            f"Do it, then run `orch.py skip --step {t['id']}` (stage {a.stage}); its dependents wait for it."
        }
        for t in open_manual(evs, tasks, merged)
    ]
    if asks:
        return _asks_action(batch, asks)
    if batch.done:
        return None
    return ask_all([{"message": f"stage {a.stage}: no task can start and a batch merge is open: see orch.jsonl"}])


def _landing_cut(a, evs, r):
    """Once a LANDING_STEPS step is satisfied the stage is on master: a task dispatch is not run against it. -> ask_main naming the held steps, else r unchanged."""
    landed = next((s for s in LANDING_STEPS if graph_merge_steps.step_satisfied(evs, s)), None)
    if landed is None or not r or r.get("action") != "dispatch":
        return r
    ids = ", ".join(d["task"] for d in r["dispatches"])
    return ask_all(
        [
            {
                "message": f"stage {a.stage} already landed (step {landed} is done): not running {ids}, the stage branch is on {MASTER_BRANCH_NAME}. Skip each with `{tool_cmd('orch.py')} skip {a.stage} --step <id>`."
            }
        ]
    )


def _final_tasks(tm, tasks):
    """The real tasks the tests and audits look at: manual steps are done; a finish phase adds the tasks of all phases before it, each with the
    folder of its phase, because every phase numbers its tasks from 1."""
    tasks = [t for t in tasks if not t.get("manual")]
    if is_finish_phase(tm):
        earlier = [{**t, TASK_FOLDER_KEY: os.path.dirname(md)} for md in earlier_phase_tasks_mds(tm) for t in parse_tasks(md)]
        tasks = [t for t in earlier if not t.get("manual")] + tasks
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
    """Final steps wait until every task is settled: a task that has events and still has a step open (a dispatch, e.g. a retry after its batch merged) gets that dispatch first; its ask (BLOCKED, tries used) is returned as the ask. -> action dict or None."""
    for t in tasks:
        if not any(e.get("task") == t["id"] for e in evs):  # not started yet: its depends, or the phase that owns it, decides
            continue
        st = next_step(a, t, history(evs, t["id"]), f"a{n + 1}")  # history() is empty after a retry marker: a reopened task starts again
        if st and st["action"] == "dispatch":
            return {"action": "dispatch", "dispatches": [st]}
        if st:
            return ask_all([st])
    return None


def _closing_phases(a, flags, tasks, evs, n):
    """Tests, docs, audits and the fix cycle, then the retro. -> first action dict or None; a dispatch from here carries `closing` true."""
    for phase in final_phases(a, flags, tasks, evs):
        r = run_phase(a, evs, phase, n)
        if r:
            return _as_closing(r)
    return _as_closing(retro_phases(a, evs, n)) if flags["retro"] else None


def _as_closing(r: dict | None) -> dict | None:
    """Mark a dispatch decision as a closing one (every task merged); other decisions pass through unchanged."""
    if r and r.get("action") == "dispatch":
        return {**r, "closing": True}
    return r


def while_running(a, r: dict) -> dict:
    """done and ask_main are answers for a stage with nothing running: while a step runs the answer is wait (the asks come after it)."""
    running = Run.of(a).in_flight
    if r["action"] in ("done", "ask_main") and running:
        return {"action": "wait", "message": f"running: {', '.join(sorted(running))}; nothing new starts before they report"}
    return r


def decide(a) -> dict:
    """The next action: _decide, but done and ask_main become wait while a step runs."""
    return while_running(a, _decide(a))


def _without_held(evs, tasks) -> list:
    """-> TASKS without those of a fix plan the start checks sent back: it is written again before they start."""
    held = held_tasks(evs, [t["id"] for t in tasks])
    return [t for t in tasks if t["id"] not in held]


def _decide(a) -> dict:
    """The tasks first (dev -> reviewer per task, each once its depends are merged, one merge batch at a time;
    the tasks of a fix plan that failed its check wait), then tests, docs, audits and the fix cycle."""
    w, log = paths(a)
    tm = os.path.join(w, TASKS_FILE)
    tasks = parse_tasks(tm)
    evs = read_jsonl(log)
    a = Run.of(a).at(orch_events=evs, wt_memo={})  # the whole log for counts that history() resets; a per-call cache of git answers (the log is the cache key)
    problem = task_list_problem(a, tm, tasks, evs)
    if problem:
        return problem
    tasks = _without_held(evs, tasks)
    flags = parse_flags(tm)
    n = sum(1 for e in evs if e["ev"] == EV_DISPATCH)
    r = _sweep_phase(a, evs, n) or _landing_cut(a, evs, _run_tasks(a, evs, tasks, flags, n))
    if r:
        return r
    tasks = _final_tasks(tm, tasks)
    if not tasks:
        return {"action": "done", "message": "no tasks"}
    if flags["merge"] and not is_finish_phase(tm):
        r = _landing_cut(a, evs, _unmerged_ask(a, evs, tasks))  # the ask stays the last fallback
        if r:
            return r
    r = _landing_cut(a, evs, _unsettled_action(a, evs, tasks, n))  # no final step while a task is still open
    if r:
        return r
    r = _closing_phases(a, flags, tasks, evs, n)
    return r or {"action": "done", "message": _done_message(tasks, flags, evs)}
