"""`cs-plan amend`: change one not-done phase row of Plan.md (note, goal, done_when, paths, depends), then check the feature and say which errors the change
left, brought or only found."""

import collections
import re

from . import cli_plan_check, plan_check, plan_check_feature
from . import plan_files as pf
from .plan_problem import Problem

AMEND_NOTE_PREFIX = "Amended: "
PHASE_NAME = re.compile(r"\b\d\d-[\w.-]*\w")  # the folder name of a phase in the text of an error
TASK_NAME = re.compile(r"\btask-\d+\b")
VALUES = re.compile(r"`[^`]*`|\S*[/.\d]\S*")  # what an error quotes: commands, paths and numbers


def amend_phase(a, phases) -> dict:
    """Apply the amend options of `a` to the phase named `a.phase` and rewrite Plan.md. Refuses an unknown phase, a done phase and an unknown depends."""
    p = pf.phase_ref(phases, a.phase)
    if p is None:
        raise pf.PlanError(f"unknown phase {a.phase}")
    if p["status"] == "done":
        raise pf.PlanError(f"phase {p['dir']} is done: amend refused")
    for dep in pf.csv(a.depends):
        if not pf.phase_ref(phases, dep):
            raise pf.PlanError(f"depends on unknown phase {dep}")
    base = a.goal or p["goal"]  # --goal replaces the goal; the note is appended to whichever goal stands
    p["goal"] = f"{base} {AMEND_NOTE_PREFIX}{a.note.strip()}".strip()
    if a.done_when:
        p["done_when"] = a.done_when
    if a.paths:
        p["paths"] = pf.csv(a.paths)
    if a.depends:
        p["depends"] = pf.csv(a.depends)
    pf.write_phases(a, phases)
    return p


def _rule_and_place(error: str) -> tuple[str, tuple[str, ...], str]:
    """-> (the rule ERROR breaks, the phases it names, the task it names or ""). The rule is its kind, or its words without what it quotes: two errors of one
    rule at one place are the same one, whatever value each found."""
    phases, task = PHASE_NAME.findall(VALUES.sub(lambda m: m[0] if PHASE_NAME.match(m[0]) else "", error)), TASK_NAME.search(error)
    return Problem.parse(error).kind or " ".join(VALUES.sub("", error).split()), tuple(phases), task[0] if task else ""


def sort_errors(before: list[str], after: list[str], phase: str) -> tuple[list[str], list[str]]:
    """-> (the errors of AFTER that stand on the row of PHASE, or whose rule and place BEFORE did not have; the ones that were there before, elsewhere)."""
    had = collections.Counter(map(_rule_and_place, before))
    mine, older = list[str](), list[str]()
    row = re.compile(rf"(?:[a-z][\w-]*: )?{re.escape(phase)}(?![\w/.-])")  # `01-x: ...` or `kind: 01-x ...`; `01-x/...` is a file of the phase
    for error in after:
        key = _rule_and_place(error)
        known = had[key] > 0 and not row.match(error)
        had[key] -= 1
        (older if known else mine).append(error)
    return mine, older


def amend(a) -> int:
    """Amend the phase, then print what the feature check finds. -> 2 while the row of this phase has an error or the change brought one, also where the
    same rule was broken there before; 0 when only older errors of other places remain. Both are named."""
    d = pf.feature_dir(a)
    before = plan_check.errors_of(plan_check_feature.check_feature(a, d)[1])
    phase = amend_phase(a, pf.read_phases(a))["dir"]
    n, probs = plan_check_feature.check_feature(a, d)
    rc = cli_plan_check.report_check(d, n, probs)
    mine, older = sort_errors(before, plan_check.errors_of(probs), phase)
    if mine:
        print(f"phase {a.phase} is written, but it is not right yet. Errors of this phase or of this change:", *mine, sep="\n  ")
    if older:
        print(f"{'Errors' if mine else f'phase {a.phase} is amended; errors'} that were there before this change, at other places:", *older, sep="\n  ")
    return 0 if older and not mine else rc
