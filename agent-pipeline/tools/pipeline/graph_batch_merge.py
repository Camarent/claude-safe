"""The late merge batch of a new-form plan: the open batch's merge ladder, index refresh and PR push, then the next batch."""

from . import graph_merge_fix, graph_merge_steps, pr_mode
from .configuration import DONE
from .graph_batch import main_step_running, pending_tasks
from .graph_legacy import batch_ladders
from .steps_phase import run_phase, step


def _batch_tail(a, evs, members, flags, key, n):
    """One late batch's merge over MEMBERS: the merge ladder of KEY, the index refresh, the PR push.

    The members are logged on the batch's base dispatch. -> an action while that is open, else None.
    """
    r = graph_merge_steps.merge_wave(a, evs, members, key, n)
    # the batch's members are fixed on its base dispatch
    graph_merge_steps.tag_dispatches(r, f"merge-{key}", [t["id"] for t in members])
    if r:
        return r
    if flags["index"] and not any(e.get("task") == f"index-{key}" for e in evs):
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
                    "after the batch merge: push the stage branch",
                )
            ],
            n,
        )
    return None


def batch_action(a, evs, tasks, flags, st, n):
    """The late batch: the open one (its ladder, index, PR push) until its ladder closes.

    Then one new batch of the passed tasks not merged yet. At most one batch is open. -> action or None.
    """
    if not flags["merge"]:
        return None
    by_id = {t["id"]: t for t in tasks}
    ladders = batch_ladders(evs)
    if ladders:
        last = ladders[-1]
        r = _batch_tail(a, evs, [by_id[i] for i in last.members if i in by_id], flags, last.key, n)
        if r or not graph_merge_steps.ladder_done(evs, last.key):  # still open: nothing new starts until it closes
            return r
    ids = pending_tasks(st, tasks)
    if not ids or main_step_running(a, evs):  # a new batch waits for a main-checkout step that runs
        return None
    return _batch_tail(a, evs, [by_id[i] for i in ids], flags, graph_merge_steps.next_batch_key(evs), n)
