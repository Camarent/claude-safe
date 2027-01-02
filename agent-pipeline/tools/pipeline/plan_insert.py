"""`plan.py task --before N`: insert a task ahead of task-N in a stage that may already be running.

A task counts as started when orch.jsonl has a dispatch or skip event for it (done or in flight). Started tasks keep their id. When no task numbered N or higher has started, the later tasks are renumbered (new = task-N); otherwise the new task takes the next free id and only the dependency order changes. N gets a `depends` edge on the new task. The new task and the other tasks are ordered by their Predicted paths alone (link_new): an overlapping task with no depends path to the new task gets an edge, and no edge closes a cycle.

When N itself has started the new task cannot go ahead of it: it takes the next free id and gets no edge on N, and the output lists the tasks that started before it.
"""

import functools
import os
import re

from . import plan_check_stage, plan_check_task, plan_derive, plan_rows, plan_ui
from . import plan_files as pf
from .configuration import project
from .plan_covers import covers_text
from .plan_edges import state_need, task_conflict, test_commands
from .plan_refusal import all_of
from .plan_undo import all_or_nothing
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


def unordered(by, a, b) -> bool:
    """True when neither task depends on the other, directly or through others: an edge between them closes no cycle."""
    return not reaches(by, a, b) and not reaches(by, b, a)


def _renumber_map(ents, before, started):
    """-> {old id: new id} shifting every task from number BEFORE up by one, or {} when one of them has started."""
    later = [e["id"] for e in ents if int(e["id"][5:]) >= before]
    if any(t in started for t in later):
        return {}
    return {t: f"task-{int(t[5:]) + 1}" for t in later}


def renumber_preview(d, before) -> dict:
    """-> {old id: new id} that `task --before BEFORE` would renumber in stage D; {} when it renumbers nothing."""
    return _renumber_map(pf.read_entries(d), int(before), pf.started_tasks(d))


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


def path_modes_of(paths) -> list[tuple[str, str]]:
    """-> the path modes of a task's derived Predicted paths (PATHS a list of path strings)."""
    return pf.path_modes(f"{pf.TASK_FIELDS['paths']}{', '.join(paths)}")


def overlaps(by, tid, modes, old, test_cmd) -> list[tuple[str, tuple[str, str]]]:
    """-> (task id, overlapping pair) for each other task that shares a path with MODES and has no depends path to TID either way.

    plan_edges.task_conflict: a shared `(rows)`, test or docs file is fine. BY = {id: entry}, OLD = {id: path_modes}.
    """
    out = []
    for o in by:
        if o == tid or not unordered(by, tid, o):
            continue
        ov = task_conflict(modes, old[o], test_cmd)
        if ov:
            out.append((o, ov))
    return out


def add_dep(e, dep):
    """Add DEP to the depends of entry E, and to its written depends when the entry keeps them."""
    e["depends"] = [*e["depends"], dep]
    if "depends_written" in e:
        e["depends_written"] = [*e["depends_written"], dep]


def link_new(ents, new, modes, old, test_cmd, before=None, started=()) -> None:
    """Order NEW by its paths alone. Each other task that overlaps NEW (see overlaps) and has no depends path to it gets an edge: NEW depends on it.

    With BEFORE (task --before N) an unstarted task from N up gets an edge on NEW instead.
    Each edge is checked against the edges made before it, so no edge closes a cycle.
    ENTS holds the other tasks (their ids and depends already renamed),
    MODES the path modes of NEW, OLD = {id: path_modes} of the others, TEST_CMD the project's test command setting.
    """
    by = {x["id"]: x for x in [*ents, new]}
    for o, _ in overlaps(by, new["id"], modes, old, test_cmd):
        if not unordered(by, new["id"], o):  # an edge made above ordered them already
            continue
        if before is not None and int(o[5:]) >= before and o not in started:
            add_dep(by[o], new["id"])
        else:
            add_dep(new, o)


def _validate(a, ents, target):
    """-> the dependency ids asked for, after the checks on the target and the dependencies."""
    if target not in {e["id"] for e in ents}:
        raise pf.PlanError(f"--before: unknown task {target}")
    deps = [x if x.startswith("task-") else f"task-{x}" for x in pf.csv(a.depends)]
    _check_deps(ents, target, deps)
    return deps


def _plan(a, d, ents, before, paths):
    """-> (new entry, renumber map).

    Changes ENTS in memory, raises on a bad request. Nothing is written. PATHS = the derived Predicted paths of the new task.
    """
    target, started = f"task-{before}", pf.started_tasks(d)
    deps = _validate(a, ents, target)
    ren = _renumber_map(ents, before, started)
    new_id = target if ren else f"task-{max(int(e['id'][5:]) for e in ents) + 1}"
    old = {ren.get(e["id"], e["id"]): pf.task_path_modes(d, e["id"]) for e in ents}
    tgt = next(e for e in ents if e["id"] == target)
    for e in ents:
        e["depends"] = [ren.get(x, x) for x in e["depends"]]
        if "depends_written" in e:
            e["depends_written"] = [ren.get(x, x) for x in e["depends_written"]]
        e["id"] = ren.get(e["id"], e["id"])
    if target not in started:
        add_dep(tgt, new_id)
    new = {
        "id": new_id,
        "title": a.title,
        "owner": a.model,
        "review": a.model,
        "type": getattr(a, "type", "") or "",
        "depends": list(dict.fromkeys(ren.get(x, x) for x in deps)),
    }
    link_new(ents, new, path_modes_of(paths), old, test_commands(a.dir), before, started)
    return new, ren


def _report_insert(d, ents, new_id, target) -> None:
    """Say that task NEW_ID is written, whatever the plan check then finds: a second run would insert it again. TARGET, which waits for it, names its files
    on the `Inputs:` line when nothing else in its text gives the reason: `--before` states that need."""
    waits = new_id in next(e["depends"] for e in ents if e["id"] == target)
    stated = waits and state_need(d, ents, new_id, target, plan_check_task.repo_of(d))
    print(f"inserted {new_id}" + (f"; {target} waits for it" if waits else "") + (" and names its files on `Inputs:`" if stated else ""))


def insert_task(a) -> tuple[int, list[str]]:
    """Apply `task --before`. -> (task count, plan check problems) of the result."""
    d = pf.stage_dir(a)
    if not os.path.exists(pf.tasks_path(d)):
        raise pf.PlanError(f"{pf.tasks_path(d)} missing: run stage-init first")
    if a.id:
        raise pf.PlanError("--before picks the id itself: leave out --id")
    ents = plan_rows.entries_to_write(d)
    paths, *_ = all_of(
        lambda: plan_derive.task_paths(a, plan_check_task.repo_of(d)),
        lambda: plan_derive.need_test(a),
        lambda: covers_text(getattr(a, "covers", "")),
        *(functools.partial(pf.mode_line, x) for x in getattr(a, "mode", None) or []),
    )
    new, ren = _plan(a, d, ents, int(a.before), paths)
    a.affected = plan_derive.affected_value(a, paths)
    began = sorted((t for t in pf.started_tasks(pf.stage_dir(a)) if TASK_ID.fullmatch(t) and t != new["id"]), key=lambda t: int(t[5:]))
    if f"task-{a.before}" in began:
        print(
            f"note: task-{a.before} has started, so the new task {new['id']} takes the next free id "
            f"and task-{a.before} does not wait for it; started before it: {', '.join(began)}"
        )
    elif not ren and any(int(t[5:]) > int(a.before) for t in began):
        print(
            f"note: a task from task-{a.before} up has started, so nothing is renumbered; "
            f"the new task is {new['id']} and task-{a.before} waits for it; started before it: {', '.join(began)}"
        )
    text = plan_derive.render_task(new, a, paths, project(a.dir))
    with all_or_nothing(d):
        _rename_files(d, ren)
        write_text(os.path.join(d, new["id"] + ".md"), text)
        pf.write_tasks(d, [*ents, new])
        plan_ui.mark_ui(d, paths, project(a.dir))
        _report_insert(d, [*ents, new], new["id"], ren.get(f"task-{a.before}", f"task-{a.before}"))
    return plan_check_stage.check_stage(d)
