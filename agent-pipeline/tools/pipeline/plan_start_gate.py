"""Start gate: `cs-wave run` refuses to start a stage whose plan check fails a start-blocking kind (START_BLOCKING_KINDS).

Only the rules in START_RULES run here, not the whole check_stage: they read TASKS.md and the task files alone, so the gate works in a repo without any claude-safe files and only reads the stage files and git state through project() (no git commands of its own).
"""

import os

from . import early_plan_state, fix_class, fix_cover, fix_round, plan_check_publish
from .configuration import DONE, EV_REPORT, KIND_FIX_PLAN, START_BLOCKING_KINDS, START_DONE_WORDING
from .configuration.event_causes import FIRST_FIX_PLAN
from .plan_files import read_entries, tasks_path
from .steps_fields import dispatch_kinds, step_kind
from .util import read_text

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
    """-> the start-check problems of the tasks the fix-plan round STEP added to stage folder D, read from the stage log EVS: the fault class headers when its
    brief asked for them, the scope of the round that answers the examiners, and the audits no task answers when its brief asked for that.
    Tasks of an older round are not looked at.
    [] when D has no TASKS.md."""
    if not os.path.exists(tasks_path(d)):
        return []
    added = fix_round.round_tasks(evs, step, [e["id"] for e in read_entries(d)])
    texts = {tid: text for tid in added if (text := read_text(os.path.join(d, f"{tid}.md")))}  # the cleanup step deletes the files of a finished stage
    probs = fix_class.class_problems(d, texts) if fix_round.class_asked(evs, step) else []
    probs += fix_class.scope_problems(d, evs, texts) if step == FIRST_FIX_PLAN else []
    return probs + (fix_cover.cover_problems(d, evs, step, texts) if fix_round.cover_asked(evs, step) else [])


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
    """-> the ask message when a fix-plan step's last event is a DONE report that still fails the start checks (its one more run came after the note); "" otherwise."""
    kinds = dispatch_kinds(evs)
    last = {e["task"]: e for e in evs if e.get("task") and step_kind(e, kinds) == KIND_FIX_PLAN}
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
