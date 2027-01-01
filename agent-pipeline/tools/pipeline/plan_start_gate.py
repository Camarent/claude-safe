"""Start gate: `cs-wave run` refuses to start a stage whose plan check fails a start-blocking kind (START_BLOCKING_KINDS).

Only the rules in START_RULES run here, not the whole check_stage: they read TASKS.md and the task files alone, so the gate works in a repo without any claude-safe files and only reads the stage files and git state through project() (no git commands of its own).
"""

import os

from . import early_plan_state, fix_cover, fix_limit, fix_scope, plan_check_publish, red_checks
from .configuration import CLEANUP_STEP, DONE, EV_DISPATCH, EV_REPORT, KIND_FIX_PLAN, START_BLOCKING_KINDS, START_DONE_WORDING
from .configuration.event_causes import FIRST_FIX_PLAN
from .plan_files import read_entries, task_paths, tasks_path
from .steps_fields import dispatch_kinds, step_kind

START_RULES = (plan_check_publish.ui_e2e_problems,)  # each rule: (stage folder, task entries, fix_plan flag) -> problem lines with a `kind:` prefix


def _kind(problem: str) -> str:
    """-> the kind of a plan check problem line: the word before its first colon."""
    return problem.split(":", 1)[0]


def start_blocking_problems(d, fix_plan: bool = False) -> list[str]:
    """-> the problem lines of stage folder D whose kind is in START_BLOCKING_KINDS. FIX_PLAN True when the plan is a fix-plan round's (its callers pass it; the rules exempt it). [] when D has no TASKS.md."""
    if not os.path.exists(tasks_path(d)):
        return []
    ents = read_entries(d)
    probs = [p for rule in START_RULES for p in rule(d, ents, fix_plan=fix_plan)]
    return [p for p in probs if _kind(p) in START_BLOCKING_KINDS]


def fix_round_problems(d, evs, step: str) -> list[str]:
    """-> the start-check problems of the tasks the fix-plan round STEP added to stage folder D, read from the stage log EVS: the
    scope of the round that answers the examiners or red checks, the findings it was asked for (fix_cover) and the limits it adds (fix_limit).
    Tasks of an older round are not looked at. That a plan holds nothing else is asked only of one whose brief said so, before its tasks start.
    [] when D has no TASKS.md."""
    if not os.path.exists(tasks_path(d)):
        return []
    texts = fix_cover.round_texts(d, evs, step)
    probs = fix_scope.scope_problems(d, evs, texts, fix_cover.dropped_entries(evs, step)) if step == FIRST_FIX_PLAN else []
    probs += fix_limit.problems(texts, fix_cover.asked_of(evs, step) or [], {tid: task_paths(d, tid) for tid in texts})
    probs += fix_cover.cover_problems(evs, step, texts)
    if not fix_cover.held_to_findings(evs, step, texts):
        return probs
    asked = fix_cover.asked_of(evs, step)
    if red_checks.answers_checks(asked):
        probs += red_checks.entry_problems(d, texts, asked or [])
    return probs + fix_cover.extra_problems(evs, step, texts)


def start_block_lines(d) -> list[str]:
    """-> the lines to print when the stage folder D may not start: its start-blocking problems, then the Done wording each kind needs. [] when the stage may start."""
    if early_plan_state.holds_record(d):
        return [f"early plan record in stage folder {d}, the stage does not start: the early plan is not accepted"]
    probs = start_blocking_problems(d)
    if not probs:
        return []
    kinds = dict.fromkeys(_kind(p) for p in probs)
    wording = [f"  a Done line must read: {START_DONE_WORDING[k]}" for k in kinds if k in START_DONE_WORDING]
    return [f"plan check fails for stage folder {d}, the stage does not start", *(f"  {p}" for p in probs), *wording]


def plan_check_ask(w, evs) -> str:
    """-> the ask message when a fix-plan step's last event is a DONE report that still fails the start checks (its runs are used up); "" otherwise.
    A plan from before the cleanup is settled: its tasks are built and audited, and the cleanup deleted their files, so the check would miss every answer."""
    kinds = dispatch_kinds(evs)
    cleaned = max((i for i, e in enumerate(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == CLEANUP_STEP), default=-1)
    last = {e["task"]: e for e in evs[cleaned + 1 :] if e.get("task") and step_kind(e, kinds) == KIND_FIX_PLAN}
    stuck = [t for t, e in last.items() if e["ev"] == EV_REPORT and e["verdict"] == DONE]
    probs = start_blocking_problems(w, fix_plan=True) if stuck else []
    probs += [p for step in stuck for p in fix_round_problems(w, evs, step)]
    if not probs:
        return ""
    steps = ", ".join(stuck)
    return (
        f"fix plan {steps} still fails the plan check; the stage does not start: {'; '.join(probs)}. "
        "Correct the task files, or accept them with `orch.py skip --step <fix plan>`"
    )
