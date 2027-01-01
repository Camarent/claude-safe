"""Dispatch helpers of the per-task state machine: the role dispatch (model, prompt, E1 why), the dirty and same-HEAD rework checks, the E1
retry prefix, and the project switches (escalation gate, pre-review, task gates). Moved out of steps.py; steps.py re-exports the names.
This module never imports pipeline.steps."""

import os

from .briefs import prompt_for, shared_text
from .configuration import (
    ENV_PREREVIEW_SKIP,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    FAIL,
    PREREVIEW_SKIP_ASK,
    PREREVIEW_SKIP_REVIEWER,
    REVIEWER,
    STEP_LABEL_REVIEW,
    WORK_DIR,
    driver_gates_on,
    project,
    tool_setting,
)
from .configuration.handoff import HANDOFF_ASKED_KEY, SYSTEM_KEY
from .configuration.verdicts import DEV
from .e1 import model_for
from .plan_files import task_type_of
from .routing_log import UNLOGGED_WHY, unlogged_routes
from .steps_history import hint
from .util import work_path, write_text
from .worktrees import job_dirty, job_heads


def task_type(a, task) -> str:
    """-> the Type of TASK (task file, else its TASKS.md row; see plan_files.task_type_of)."""
    return task_type_of(getattr(a, "dir", "."), a.stage, task["id"])


def is_report(a, task) -> bool:
    """True when the task file says `Type: report`: its deliverable is a file, not a repo diff (no quality run; the local pre-review judges the file, Sonnet reviewer)."""
    return task_type(a, task) == "report"


def dispatch_task(a, task, rid, role, rework=None, free=False, mine=()) -> dict:
    """The dispatch of ROLE; a dev or reviewer takes its model and its E1 `why` from e1.model_for on the task's events MINE (no event: Haiku)."""
    model, why = model_for(role, task, mine)
    d = {
        "free": free,  # logged on the dispatch event: a rework after a local pre-review FAIL is not a dev try
        "action": "dispatch",
        "id": rid,
        "agent": role,
        "model": model,
        "task": task["id"],
        "role": role,
        "prompt": prompt_for(a, task, role, rework, rid),
    }
    if role in (DEV, REVIEWER):
        d[SYSTEM_KEY] = shared_text(a, task, role)
    if role == DEV:
        d[HANDOFF_ASKED_KEY] = True  # logged on the dispatch event: cs-report holds only a session whose brief asked for the note to it
    if why:
        d["why"] = why
    if unlogged_routes([{"ev": EV_DISPATCH, **d}]):  # a Sonnet route with no E1 letter: named in the log, never silent
        d["why"] = UNLOGGED_WHY
    return d


def _dirty_rework(a, task, mine, rid) -> dict | None:
    """Uncommitted files in the job worktree after a dev DONE: back to the dev (a failed try under MAX_TRIES) with the file list as its rework file; None when clean."""
    dirty = job_dirty(a, task["id"])
    if not dirty:
        return None
    f = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), f"dirty-{task['id']}-{rid}.md", create=True)
    write_text(
        f,
        f"The job worktree has uncommitted changes, so it cannot be reviewed:\n{chr(10).join('- ' + x for x in dirty[:20])}\n"
        "Commit them with wt.py commit if they belong to the task, otherwise remove the change by editing the file back by hand. NEVER run `git checkout --`, `git restore` or `git reset`: they destroy work. The worktree must be clean before review.\n",
    )
    return dispatch_task(a, task, rid, "dev", rework=f, mine=mine)


def disp_reviewer(a, task, rid, mine=()) -> dict:
    """The reviewer dispatch, model and why from e1.model_for. A dirty job worktree goes back to the dev."""
    back = _dirty_rework(a, task, mine, rid)
    if back:
        return back
    d = dispatch_task(a, task, rid, "reviewer", mine=mine)
    d["head"] = job_heads(a, task["id"])  # logged on the dispatch event: a later rework with the same HEAD added no commit
    return d


def _same_head_fail(a, task, mine) -> dict | None:
    """The last reviewer report when it is a FAIL and the job HEAD is still the one it saw (no commit since), else None. A lead's
    `retry --from review` written after that FAIL reruns the reviewer on the same head, so it is not a FAIL to ask about."""
    fail = next((e for e in reversed(mine) if e["ev"] == EV_REPORT and e.get("role") == "reviewer"), None)
    if not fail or fail["verdict"] != FAIL or _review_retry_after(a, task, fail):
        return None
    old = _dispatch_head(mine, fail)
    return fail if old and old == job_heads(a, task["id"]) else None


def _review_retry_after(a, task, fail) -> bool:
    """True when the lead wrote `retry --from review` (not auto) after reviewer report FAIL in the task's whole event log. history() drops
    the reviewer events before that marker, so the log (orch_events) is read here; no log, no marker."""
    full = [e for e in (getattr(a, "orch_events", None) or []) if e.get("task") == task["id"]]
    fail_at = next((k for k, e in enumerate(full) if e["ev"] == EV_REPORT and e.get("id") == fail["id"]), -1)
    return fail_at >= 0 and any(e["ev"] == EV_RETRY and e.get("from") == STEP_LABEL_REVIEW and not e.get("auto") for e in full[fail_at + 1 :])


def _dispatch_head(mine, rep) -> str:
    """The job HEAD logged on the dispatch of report REP ("" when none)."""
    disp = next((e for e in mine if e["ev"] == EV_DISPATCH and e["id"] == rep["id"]), None)
    return (disp or {}).get("head") or ""


def no_commit_ask(a, task, mine) -> dict | None:
    """An ask_main when the job HEAD is the one the last reviewer FAIL saw (the rework added no commit), else None: no second paid review of the same code."""
    fail = _same_head_fail(a, task, mine)
    if fail is None:
        return None
    return {
        "action": "ask_main",
        "message": f"{task['id']}: rework added no commit since reviewer FAIL {fail['id']}; the reviewer is not run again on the same code. "
        f"Decide: fix by hand and commit, `orch.py retry`, or `orch.py skip`; finding {fail['file']}" + hint(a, task["id"], STEP_LABEL_REVIEW),
    }


def role_tries(mine, role, model=None) -> int:
    return sum(1 for e in mine if e["ev"] == EV_DISPATCH and e["role"] == role and not e.get("free") and (model is None or e["model"] == model))


def step_limit(a, name: str) -> int:
    """-> the tool setting NAME (MAX_TRIES, MAX_ROUNDS, PREREVIEW_FREE_ROUNDS, GATE_FREE_ROUNDS) of the project of A."""
    return tool_setting(name, getattr(a, "dir", None))


def tries_used_up(a, mine, role: str) -> bool:
    """-> True when the task's tries of `role` have reached MAX_TRIES (the cap is used up)."""
    return role_tries(mine, role) >= step_limit(a, "MAX_TRIES")


def tries_ask(a, tid: str, role: str) -> str:
    """-> the ask for a task whose tries of `role` are used up; a used-up reviewer cap names the retry from the review."""
    return f"{tid}: {step_limit(a, 'MAX_TRIES')} {role} tries used" + hint(a, tid, STEP_LABEL_REVIEW if role == REVIEWER else "")


def capped(a, task, mine, r) -> dict | None:
    """-> an ask dict when the dispatch `r` would run a dev or reviewer past MAX_TRIES tries of its role, else `r` unchanged."""
    if r and r.get("action") == "dispatch" and r["agent"] in ("dev", "reviewer") and tries_used_up(a, mine, r["agent"]):
        return {"action": "ask_main", "message": tries_ask(a, task["id"], r["agent"])}
    return r


def _is_lead_retry(e) -> bool:
    """True for a retry marker the lead wrote: not auto, not from the script or the review step."""
    return not e.get("auto") and e.get("from") not in ("script", "review")


def lead_retry_prefix(a, task) -> list | None:
    """The task's events before its last retry marker when that marker is the lead's (not auto, script or review) and the last dev report before it was an ESCALATE, else None: history() hid those events, e1.model_for reads them (E1(b))."""
    raw = [e for e in (getattr(a, "orch_events", None) or []) if e.get("task") == task["id"]]
    i = next((k for k in range(len(raw) - 1, -1, -1) if raw[k]["ev"] == EV_RETRY), None)
    if i is None or i != len(raw) - 1 or not _is_lead_retry(raw[i]):
        return None
    return raw[:i] if _last_report_is_dev_escalate(raw[:i]) else None


def _last_report_is_dev_escalate(evs) -> bool:
    """True when the last dev or reviewer report in EVS is a dev ESCALATE."""
    rep = next((e for e in reversed(evs) if e["ev"] == EV_REPORT and e.get("role") in ("dev", "reviewer")), None)
    return rep is not None and rep["role"] == "dev" and rep["verdict"] == ESCALATE


def gate_on(a) -> bool:
    return bool(project(getattr(a, "dir", ".")).get("gate", True))


def prereview_skip(a) -> str:
    """What a skipped local pre-review leads to: env ENV_PREREVIEW_SKIP, else the `prereview_skip` setting; an unknown value means the paid reviewer."""
    v = os.environ.get(ENV_PREREVIEW_SKIP) or project(getattr(a, "dir", ".")).get("prereview_skip")
    return v if v == PREREVIEW_SKIP_ASK else PREREVIEW_SKIP_REVIEWER


def task_gates_on(a) -> bool:
    return driver_gates_on(project(getattr(a, "dir", ".")))


def prereview_on(a) -> bool:
    return bool(project(getattr(a, "dir", ".")).get("prereview", False))
