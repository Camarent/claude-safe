"""The phase commands of cs-plan (plan-init, phase, phase-done, next-phase): the Plan.md phase rows of a feature."""

import os

from . import plan_files as pf
from .configuration import PLAN_FILE
from .plan_backup import backup_root_plan
from .plan_phases import PHASE_PREFIX
from .util import jprint


def cmd_plan_init(a) -> int:
    backup_root_plan(pf.feature_dir(a))
    pf.init_plan(a)
    return 0


def _validate_phase_args(a, phases):
    """Raise PlanError for a bad `phase` request; return the `--before` phase ref (or None)."""
    if not os.path.exists(pf.plan_path(a)):
        raise pf.PlanError(f"{PLAN_FILE} missing: run plan-init first")
    if a.after and a.before:
        raise pf.PlanError("--after and --before: give one of them")
    if pf.phase_ref(phases, a.name):
        raise pf.PlanError(f"phase {a.name} exists")
    for dep in pf.csv(a.depends):
        if not pf.phase_ref(phases, dep):
            raise pf.PlanError(f"depends on unknown phase {dep}")
    before = pf.phase_ref(phases, a.before) if a.before else None
    if a.before and before is None:
        raise pf.PlanError(f"--before: unknown phase {a.before}")
    return before


def _resolve_deps(a, phases, before):
    """Depends of the new phase: --depends, else --after's phase, else the phase before `before`."""
    prev = []  # the phase before `before` (none when first)
    if before is not None and phases.index(before):
        prev = [phases[phases.index(before) - 1]["dir"]]
    after = pf.phase_ref(phases, a.after) if a.after else None  # None when --after names no phase
    return pf.csv(a.depends) or ([after["dir"]] if after else prev)


def _check_overlap(a, phases, paths, deps, before):
    """Raise PlanError when `paths` overlap an existing phase that is not ordered against the new one."""
    probe = {
        "dir": a.name,
        "depends": deps + ([before["dir"]] if before else []),
    }  # the new phase, so ordering sees its depends chain (and `before` waits for it)
    for p in phases:
        ov = pf.phase_overlap(paths, p["paths"])
        if ov and not pf.phases_ordered([*phases, probe], a.name, p["dir"]):
            raise pf.PlanError(f"paths overlap with phase {p['dir']}: {ov[0]} / {ov[1]}")


def _new_phase(a, phases, paths, deps):
    """The phase record; numbered `NN-name` unless placed with --after/--before."""
    nn = max([int(p["dir"][:2]) for p in phases] or [0]) + 1
    bare = PHASE_PREFIX.sub("", a.name, count=1)  # `--name 01-x` gives 01-x, not 01-01-x
    return {
        "dir": a.name if (a.after or a.before) else f"{nn:02d}-{bare}",
        "goal": a.goal,
        "done_when": a.done_when,
        "depends": deps,
        "paths": paths,
        "status": "todo",
        "tasks": a.tasks,
    }


def _place_phase(a, phases, new):
    """The phase list with `new` inserted at --before, after --after, or appended."""
    if a.before:
        return pf.insert_before(a, phases, new, a.before)
    if a.after:
        return pf.insert_phase(a, phases, new, a.after)
    return [*phases, new]


def cmd_phase(a) -> int:
    phases, paths = pf.read_phases(a), pf.csv(a.paths)
    before = _validate_phase_args(a, phases)
    deps = _resolve_deps(a, phases, before)
    _check_overlap(a, phases, paths, deps, before)
    new = _new_phase(a, phases, paths, deps)
    pf.write_phases(a, _place_phase(a, phases, new))
    os.makedirs(os.path.join(pf.feature_dir(a), "phases", new["dir"]), exist_ok=True)
    jprint({"phase": new["dir"]})
    return 0


def cmd_phase_done(a) -> int:
    return mark_phase_done(a, a.name)


def mark_phase_done(a, name) -> int:
    phases = pf.read_phases(a)
    p = pf.phase_ref(phases, name)
    if not p:
        raise pf.PlanError(f"unknown phase {name}")
    p["status"] = "done"
    pf.write_phases(a, phases)
    return 0


def cmd_next_phase(a) -> int:
    phases = pf.read_phases(a)
    p = pf.next_open_phase(phases)
    jprint(
        {**p, "folder": os.path.join(pf.feature_dir(a), "phases", p["dir"])} if p else {"phase": None, "all_done": all(x["status"] == "done" for x in phases)}
    )
    return 0
