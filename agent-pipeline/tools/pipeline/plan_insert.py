"""`plan.py task --before N`: insert a task ahead of task-N in a stage that may already be running.

A task counts as started when orch.jsonl has a dispatch or skip event for it (done or in flight). Started tasks keep their id and wave. When no task numbered N or higher has started, the later tasks are renumbered (new = task-N); otherwise the new task takes the next free id and only the dependency order changes. N gets a `depends` edge on the new task, the new task gets one on each earlier-wave task whose Predicted paths conflict with its own (the wave-chain rule of plan check), N and its dependents move to later waves where needed, and a started task that would have to wait is refused.

When N itself has started the new task cannot go ahead of it: it takes the next free id and the earliest wave in which no task has started (no edge on N), and the output lists the tasks that started before it.
"""

import os
import re

from . import plan_check_stage, plan_check_task, plan_derive
from . import plan_files as pf
from .configuration import project
from .util import read_text, write_text

TASK_REF = re.compile(r"(?<=/)task-\d+(?=/)|\btask-(\d+)\b")  # a path segment `/task-N/` (a worktree dir) keeps its name: group 1 is None for it
TASK_REF_BEFORE = re.compile(r"task-\d+/\Z")  # a task id and a slash right before a match: the match is a list member, not a path segment
TASK_ID = re.compile(r"task-\d+")  # started_tasks also returns step ids such as `final-test`


def reaches(by, start, goal):
    """True when GOAL is START or one of its (transitive) dependencies."""
    seen, todo = set(), [start]
    while todo:
        t = todo.pop()
        if t == goal:
            return True
        if t not in seen:
            seen.add(t)
            todo += by[t]["depends"] if t in by else []
    return False


def _renumber_map(ents, before, started):
    """-> {old id: new id} shifting every task from number BEFORE up by one, or {} when one of them has started."""
    later = [e["id"] for e in ents if int(e["id"][5:]) >= before]
    if any(t in started for t in later):
        return {}
    return {t: f"task-{int(t[5:]) + 1}" for t in later}


def shift_waves(ents, started):
    """Move tasks to the wave after their dependencies (until stable). Refuses a started task that would have to move."""
    by = {e["id"]: e for e in ents}
    moved = True
    while moved:
        moved = False
        for e in ents:
            need = max([by[x]["wave"] for x in e["depends"]] or [0]) + 1
            if e["wave"] < need:
                if e["id"] in started:
                    raise pf.PlanError(
                        f"{e['id']} has started and would have to wait for the new task (wave {e['wave']} -> {need}): wait for it or add the task after it"
                    )
                e["wave"] = need
                moved = True


def _first_idle_wave(ents, started):
    """The earliest wave in which no task has started (the one after the last started wave, or wave 1)."""
    busy = [e["wave"] for e in ents if e["id"] in started]
    return max(busy, default=0) + 1


def _check_deps(ents, target, deps):
    by = {e["id"]: e for e in ents}
    for dep in deps:
        if dep not in by:
            raise pf.PlanError(f"depends on unknown {dep}")
        if reaches(by, dep, target):
            raise pf.PlanError(f"cycle: {dep} depends on {target}, which would wait for the new task")


def _ref_target(m, ren):
    """-> the text a TASK_REF match becomes: a path segment keeps its name; a mention, also one in a slash list (task-3/task-4), takes its renamed id."""
    if m.group(1) is None and not TASK_REF_BEFORE.search(m.string, 0, m.start()):
        return m[0]
    return ren.get(m[0], m[0])


def _rename_files(d, ren):
    """Rename task files (highest number first) and rewrite the task ids inside every task file."""
    for old in sorted(ren, key=lambda t: -int(t[5:])):
        f = os.path.join(d, old + ".md")
        if os.path.exists(f):
            os.rename(f, os.path.join(d, ren[old] + ".md"))
    for name in os.listdir(d):
        if re.fullmatch(r"task-\d+\.md", name):
            f = os.path.join(d, name)
            write_text(f, TASK_REF.sub(lambda m: _ref_target(m, ren), read_text(f)))


def set_wave(d, e):
    f = os.path.join(d, e["id"] + ".md")
    if os.path.exists(f):
        write_text(f, re.sub(r"(?m)^Wave: W\d+", f"Wave: W{e['wave']}", read_text(f), count=1))


def set_depends(d, e):
    """Keep the `Depends:` line of task-N.md equal to the TASKS.md bullet depends; the file is written only when the line changes."""
    f = os.path.join(d, e["id"] + ".md")
    if os.path.exists(f):
        txt = read_text(f)
        new = pf.set_depends_line(txt, pf.written_depends(e))
        if new != txt:
            write_text(f, new)


def _chain_overlaps(ents, new, paths, old_paths):
    """The wave-chain rule of plan check (pf.wave_conflict across waves needs a depends chain): add the new task's depends edge on each earlier-wave task whose paths conflict with it. Skips tasks the new one already reaches and tasks that reach the new one (the edge would close a cycle); same-wave overlaps stay an error (_check_overlap)."""
    new_modes = pf.path_modes(f"{pf.TASK_FIELDS['paths']}{', '.join(paths)}")
    by = {e["id"]: e for e in ents}
    by[new["id"]] = new
    for e in ents:
        if e["wave"] >= new["wave"] or reaches(by, new["id"], e["id"]) or reaches(by, e["id"], new["id"]):
            continue
        if pf.wave_conflict(new_modes, old_paths[e["id"]]):
            new["depends"] = [*new["depends"], e["id"]]


def settle_wave(ents, new, paths, old_paths, given, fallback) -> None:
    """Set the wave and depends of NEW (a task whose derived PATHS are known). With GIVEN (--wave) the wave is GIVEN and no edge is added: the wave-chain and same-wave rules of plan check decide. Without it, every earlier task sharing a path becomes a dependency and NEW lands after the latest of them; with none, NEW takes FALLBACK (its default wave)."""
    new["wave"] = given if given is not None else max([e["wave"] for e in ents], default=0) + 1  # provisional: every task so far is earlier
    if given is not None:
        return
    _chain_overlaps(ents, new, paths, old_paths)
    dep_wave = max((e["wave"] for e in [*ents, new] if e["id"] in new["depends"]), default=0) + 1 if new["depends"] else 0
    new["wave"] = max(fallback, dep_wave)


def _check_overlap(ents, new, paths, old_paths):
    """The new task must not share paths with another task of its (final) wave: the rule of plan check (pf.wave_conflict, so a shared `(rows)` file is fine). PATHS = the new task's `--paths` items, OLD_PATHS = {id: path_modes}."""
    new_modes = pf.path_modes(f"{pf.TASK_FIELDS['paths']}{', '.join(paths)}")
    for e in ents:
        ov = e["wave"] == new["wave"] and pf.wave_conflict(new_modes, old_paths[e["id"]])
        if ov:
            raise pf.PlanError(f"{new['id']} and {e['id']} share paths in wave {new['wave']}: {ov[0]} / {ov[1]}")


def _validate(a, ents, target, started):
    """-> the dependency ids asked for, after the checks on the target and the dependencies."""
    if target not in {e["id"] for e in ents}:
        raise pf.PlanError(f"--before: unknown task {target}")
    deps = [x if x.startswith("task-") else f"task-{x}" for x in pf.csv(a.depends)]
    _check_deps(ents, target, deps)
    return deps


def _default_wave(ents, by, deps, target, started) -> int:
    """-> the wave of the new task when --wave is not given: after its latest dependency, else the first idle wave if TARGET started, else TARGET's own wave."""
    if deps:
        return max(by[x]["wave"] for x in deps) + 1
    if target in started:
        return _first_idle_wave(ents, started)
    return by[target]["wave"]


def _plan(a, d, ents, before, paths):
    """-> (new entry, renumber map, old wave per new id); changes ENTS in memory, raises on a bad request. Nothing is written. PATHS = the derived Predicted paths of the new task."""
    target, started = f"task-{before}", pf.started_tasks(d)
    deps = _validate(a, ents, target, started)
    ren = _renumber_map(ents, before, started)
    new_id = target if ren else f"task-{max(int(e['id'][5:]) for e in ents) + 1}"
    by = {e["id"]: e for e in ents}
    fallback = _default_wave(ents, by, deps, target, started)
    old_paths = {ren.get(e["id"], e["id"]): pf.task_path_modes(d, e["id"]) for e in ents}
    old_wave = {ren.get(e["id"], e["id"]): e["wave"] for e in ents}
    for e in ents:
        e["depends"] = [ren.get(x, x) for x in e["depends"]]
        if "depends_written" in e:
            e["depends_written"] = [ren.get(x, x) for x in e["depends_written"]]
        e["id"] = ren.get(e["id"], e["id"])
    if target not in started:
        by[target]["depends"] = [*by[target]["depends"], new_id]
        by[target]["depends_written"] = [*by[target]["depends_written"], new_id]
    new = {
        "id": new_id,
        "title": a.title,
        "owner": a.model,
        "wave": fallback,
        "review": a.model,
        "type": getattr(a, "type", "") or "",
        "depends": [ren.get(x, x) for x in deps],
    }
    settle_wave(ents, new, paths, old_paths, a.wave, fallback)
    shift_waves([*ents, new], started)
    _check_overlap(ents, new, paths, old_paths)
    return new, ren, old_wave


def insert_task(a) -> tuple[int, list[str]]:
    """Apply `task --before`. -> (task count, plan check problems) of the result."""
    d = pf.stage_dir(a)
    if not os.path.exists(pf.tasks_path(d)):
        raise pf.PlanError(f"{pf.tasks_path(d)} missing: run stage-init first")
    if a.id:
        raise pf.PlanError("--before picks the id itself: leave out --id")
    ents = pf.read_entries(d)
    paths = plan_derive.task_paths(a, plan_check_task.repo_of(d))
    new, ren, old_wave = _plan(a, d, ents, int(a.before), paths)
    a.affected = plan_derive.affected_value(a, paths)
    began = sorted((t for t in pf.started_tasks(pf.stage_dir(a)) if TASK_ID.fullmatch(t) and t != new["id"]), key=lambda t: int(t[5:]))
    if f"task-{a.before}" in began:
        print(
            f"note: task-{a.before} has started, so the new task {new['id']} runs in wave {new['wave']}, the first wave with no started task; started before it: {', '.join(began)}"
        )
    elif not ren:
        print(
            f"note: a task from task-{a.before} up has started, so nothing is renumbered; the new task is {new['id']} and task-{a.before} waits for it; started before it: {', '.join(began)}"
        )
    _rename_files(d, ren)
    write_text(os.path.join(d, new["id"] + ".md"), plan_derive.render_task(new, a, paths, project(a.dir)))
    for e in ents:
        if e["wave"] != old_wave[e["id"]]:
            set_wave(d, e)
        set_depends(d, e)  # renumbering rewrote the ids in TASKS.md depends: the file lines follow
    pf.write_tasks(d, [*ents, new])
    pf.mark_ui(d, paths, project(a.dir))
    return plan_check_stage.check_stage(d)
