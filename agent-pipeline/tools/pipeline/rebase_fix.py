"""A rebase conflict of a retried task goes to the merge resolver, with the rounds and the ask of a merge-step conflict.
`retry` records the conflict on its retry event; the task's next step is then the Sonnet merger (step merge-fix-<task>) before any dev."""

import os
import re

from . import gitx, worktree_refresh
from .briefs_text import tail
from .configuration import BLOCKED, DONE, EV_DISPATCH, EV_RETRY, EV_SKIP, MODEL_SONNET, PICK_BACKUP_REF, allowed
from .configuration.merge_steps import MERGE_FIX_STEP_PREFIX, MERGE_FIX_TASK_RE
from .graph_merge_fix import MERGE_FIX_HOW, fix_rounds, flag_resolved, round_tag
from .steps_history import history
from .steps_phase import run_step, step
from .util import append_event, read_jsonl


def record(a, err, resolve) -> dict | None:
    """-> the `conflict` field of the retry event for the RefreshConflictError ERR. RESOLVE is the by-hand command for the lead.
    None when no merger can take it: no conflicted file (a hung rebase), the rebase left in place, or merge_fix_tries 0."""
    if err.rebasing or not err.files or fix_rounds(a) < 1:
        return None
    onto = gitx.out(err.path, "rev-parse", err.base)  # a sha: the stage may move again while the merger runs
    tip = gitx.out(err.path, "rev-parse", "HEAD")  # the aborted rebase left the branch on its old tip
    gitx.out(err.path, "update-ref", f"{PICK_BACKUP_REF}/{tip}", tip)
    return {"base": err.base, "onto": onto, "tip": tip, "path": err.path, "files": err.files, "resolve": resolve}


def task_of(sid) -> str | None:
    """-> the task id of a merger step id `merge-fix-<task>[-<round>]`, else None (a merge-step id included)."""
    m = re.fullmatch(MERGE_FIX_TASK_RE, sid or "")
    return m.group(1) if m else None


def reset(log, tid) -> None:
    """A new conflict of task TID: the merger rounds of an earlier one start fresh."""
    seen = {e.get("task") for e in read_jsonl(log)}
    for sid in sorted(s for s in seen if task_of(s) == tid):
        append_event(log, {"ev": EV_RETRY, "task": sid, "note": f"retry of {tid}"})


def _pending(evs, tid) -> dict | None:
    """-> the conflict of TID's last retry while the task was neither dispatched nor skipped since, else None."""
    mine = [e for e in evs if e.get("task") == tid]
    for e in reversed(mine):
        if e["ev"] in (EV_DISPATCH, EV_SKIP):
            return None
        if e["ev"] == EV_RETRY:
            return e.get("conflict")
    return None


def _prompt(a, c) -> str:
    git = f"git -C {c['path']}"
    return (
        f"CONFLICT-RESOLVE MODE (Sonnet merger): you MAY edit files to resolve conflicts. "
        f"Stage {a.stage}: the rebase of the job branch in {c['path']} onto `{c['base']}` conflicts in {', '.join(c['files'])}. "
        f"This brief replaces the merge procedure: run `{git} rebase {c['onto']}`, resolve each stop keeping both sides' intent, "
        f"then `{git} -c core.editor=true rebase --continue`, until the rebase is finished. {MERGE_FIX_HOW}"
        f"Never `rebase --skip` or `reset`: every commit of the job must survive. For a commit that ends up empty, run "
        f"`{git} commit --allow-empty -C REBASE_HEAD`, then continue. "
        "Do not merge into the stage branch, do not remove the worktree or the branch. "
        + tail(
            a,
            "{rid}",
            allowed(DONE, BLOCKED),
            "one `RESOLVED: <path>: both|dev|target: <why>` line per resolved file, or (BLOCKED) the files you could not resolve and why; "
            f"on BLOCKED run `{git} rebase --abort`",
        )
    )


def _running(evs, sid) -> bool:
    mine = history(evs, sid)
    return bool(mine) and mine[-1]["ev"] == EV_DISPATCH


def _lost_ask(tid, c, lost) -> dict:
    return {
        "action": "ask_main",
        "message": f"{tid}: the rebased job branch lacks its commit(s) {', '.join(lost)}; old tip {c['tip']} (ref {PICK_BACKUP_REF}/{c['tip']}). "
        f"By hand: git -C {c['path']} reset --hard {c['tip']}, then {c['resolve']}",
    }


def action(a, tid, rid) -> dict | None:
    """-> the step TID needs before its own next one while a retry's rebase conflict is open: the merger dispatch (id RID), a wait,
    or an ask when the merger could not resolve it. None: no open conflict, or the job branch is rebased with all its commits.
    While no merger round runs, a rebase left in progress is aborted first."""
    evs = getattr(a, "orch_events", None) or []
    c = _pending(evs, tid)
    if not c or not os.path.isdir(c["path"]):
        return None
    tags = [round_tag("", n) for n in range(1, fix_rounds(a) + 1)]
    if not any(_running(evs, f"{MERGE_FIX_STEP_PREFIX}{tid}{rt}") for rt in tags):
        worktree_refresh.abort_leftover(c["path"])
    for rt in tags:
        st = step(f"{MERGE_FIX_STEP_PREFIX}{tid}{rt}", "merger", MODEL_SONNET, _prompt(a, c), {DONE}, None, "retry rebase conflict")
        r = run_step(a, evs, st, rid)
        if r:
            if r["action"] == "ask_main":
                r["message"] += f". By hand: {c['resolve']}"
            return r
        flag_resolved(a, tid, rt)
        if worktree_refresh.rebased_onto(c["path"], c["onto"]):
            lost = worktree_refresh.lost_commits(c["path"], c["onto"], c["tip"])
            return _lost_ask(tid, c, lost) if lost else None
    return {"action": "ask_main", "message": f"{tid}: the job branch is still not rebased after the merger. By hand: {c['resolve']}"}
