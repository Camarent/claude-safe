"""A rebase conflict of a retried task goes to the merge resolver, with the rounds and the ask of a merge-step conflict.
`retry` records the conflict on its retry event; the task's next step is then the Sonnet merger (step merge-fix-<task>) before any dev."""

import os

from . import gitx, worktree_refresh
from .briefs import tail
from .configuration import BLOCKED, DONE, EV_DISPATCH, EV_RETRY, MODEL_SONNET, allowed
from .graph_merge_fix import MERGE_FIX_HOW, fix_rounds, flag_resolved, round_tag
from .steps_phase import run_step, step
from .util import append_event, read_jsonl


def record(a, err, resolve) -> dict | None:
    """-> the `conflict` field of the retry event for the RefreshConflictError ERR. RESOLVE is the by-hand command for the lead.
    None when no merger can take it: no conflicted file (a hung rebase), the rebase left in place, or merge_fix_tries 0."""
    if err.rebasing or not err.files or fix_rounds(a) < 1:
        return None
    onto = gitx.out(err.path, "rev-parse", err.base)  # a sha: the stage may move again while the merger runs
    return {"base": err.base, "onto": onto, "path": err.path, "files": err.files, "resolve": resolve}


def reset(log, tid) -> None:
    """A new conflict of task TID: the merger rounds of an earlier one start fresh."""
    seen = {e.get("task") for e in read_jsonl(log)}
    for sid in sorted(s for s in seen if s and s.startswith(f"merge-fix-{tid}")):
        append_event(log, {"ev": EV_RETRY, "task": sid, "note": f"retry of {tid}"})


def _pending(evs, tid) -> dict | None:
    """-> the conflict of TID's last retry while no step of the task was dispatched since, else None."""
    mine = [e for e in evs if e.get("task") == tid]
    for e in reversed(mine):
        if e["ev"] == EV_DISPATCH:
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
        "Do not merge into the stage branch, do not remove the worktree or the branch. "
        + tail(
            a,
            "{rid}",
            allowed(DONE, BLOCKED),
            "one `RESOLVED: <path>: both|dev|target: <why>` line per resolved file, or (BLOCKED) the files you could not resolve and why; "
            f"on BLOCKED run `{git} rebase --abort`",
        )
    )


def action(a, tid, rid) -> dict | None:
    """-> the step TID needs before its own next one while a retry's rebase conflict is open: the merger dispatch (id RID), a wait,
    or an ask when the merger could not resolve it. None: no open conflict, or the job branch is rebased."""
    evs = getattr(a, "orch_events", None) or []
    c = _pending(evs, tid)
    if not c or not os.path.isdir(c["path"]):
        return None
    for round_no in range(1, fix_rounds(a) + 1):
        rt = round_tag("", round_no)
        st = step(f"merge-fix-{tid}{rt}", "merger", MODEL_SONNET, _prompt(a, c), {DONE}, None, "retry rebase conflict")
        r = run_step(a, evs, st, rid)
        if r:
            if r["action"] == "ask_main":
                r["message"] += f". By hand: {c['resolve']}"
            return r
        flag_resolved(a, tid, rt)
        if worktree_refresh.rebased_onto(c["path"], c["onto"]):
            return None
    return {"action": "ask_main", "message": f"{tid}: the job branch is still not rebased after the merger. By hand: {c['resolve']}"}
