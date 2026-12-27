"""plan.py cli, the batch command and the edit-task dependency helpers: `batch` parses every JSON task entry first, then adds them through the `task` command and rolls the stage dir back on failure; the helpers of `edit-task` check new paths, add dependencies, and print their report. pipeline.cli_plan re-exports these names."""

import io
import json
import os
from contextlib import redirect_stderr

from . import plan_check_stage, plan_check_task, plan_covers, plan_derive, plan_insert
from . import plan_files as pf
from .util import read_text

RECOMPUTED_BY = frozenset({"done", "test", "also"})  # an edit of one of these fields derives Predicted paths and Affected tests again


def batch_args(a, i, t, parser):
    """-> the parsed `task` arguments of batch entry I (the same parser as `cs-plan task`). An argument error is a PlanError."""
    if not isinstance(t, dict) or not {"before", "stage", "dir"}.isdisjoint(t):
        raise pf.PlanError(f"task #{i} must be a JSON object without `before`, `stage` or `dir`")
    argv = ["task", f"--stage={a.stage}", f"--dir={a.dir}"]
    for k, v in t.items():
        argv.append(f"--{k.replace('_', '-')}={','.join(map(str, v)) if isinstance(v, list) else v}")
    err = io.StringIO()
    try:
        with redirect_stderr(err):
            args = parser().parse_args(argv)
    except SystemExit:
        raise pf.PlanError(f"task #{i} has invalid arguments: {(err.getvalue().strip().splitlines() or ['?'])[-1]}") from None
    if args.id and not args.id.strip().isdigit():  # _add_task does int(a.id): a non-number must fail here, before any write
        raise pf.PlanError(f"task #{i} has invalid id: {args.id!r}")
    return args


def _snapshot(d):
    """The files directly in stage dir D (name -> bytes), or None when D is missing."""
    if not os.path.isdir(d):
        return None
    out = {}
    for n in os.listdir(d):
        if os.path.isfile(os.path.join(d, n)):
            with open(os.path.join(d, n), "rb") as f:
                out[n] = f.read()
    return out


def _restore(d, snap):
    """Put stage dir D back to the SNAP files: drop new files, rewrite changed ones."""
    if snap is None:
        return
    for n in os.listdir(d):
        if os.path.isfile(os.path.join(d, n)) and n not in snap:
            os.remove(os.path.join(d, n))
    for n, data in snap.items():
        with open(os.path.join(d, n), "rb") as f:
            same = f.read() == data
        if not same:
            with open(os.path.join(d, n), "wb") as f:
                f.write(data)


def cmd_batch(a, parser, run_task) -> int:
    """`batch --stage S --file tasks.json`: add every task of the JSON list through `cs-plan task`. All entries are parsed first; a bad entry adds none. A task that fails later rolls the stage dir back, so none is added."""
    try:
        text = read_text(a.file, None)  # None for a missing file
    except OSError as e:
        raise pf.PlanError(f"cannot read {a.file}: {e.strerror or e}") from None
    if text is None:
        raise pf.PlanError(f"cannot read {a.file}: no such file")
    try:
        tasks = json.loads(text)
    except ValueError as e:
        raise pf.PlanError(f"{a.file} is not valid JSON: {e}") from None
    if not isinstance(tasks, list):
        raise pf.PlanError(f"{a.file} must hold a JSON list of tasks")
    parsed = [batch_args(a, i, t, parser) for i, t in enumerate(tasks, 1)]
    d = pf.stage_dir(a)
    snap = _snapshot(d)
    for i, b in enumerate(parsed, 1):
        try:
            run_task(b)
        except pf.PlanError as e:
            _restore(d, snap)
            raise pf.PlanError(f"task #{i} failed, none added: {e}") from None
        except BaseException:  # an OSError or any other failure midway must not leave earlier tasks behind
            _restore(d, snap)
            raise
    print(f"OK {len(parsed)} tasks")
    return 0


def _check_new_paths(d, ents, e, tid, v):
    """A paths edit must not overlap another task of the same wave."""
    new_modes = pf.path_modes(f"{pf.TASK_FIELDS['paths']}{v}")
    for o in ents:
        ov = o["id"] != tid and e and o["wave"] == e["wave"] and pf.wave_conflict(new_modes, pf.task_path_modes(d, o["id"]))
        if ov:
            raise pf.PlanError(f"{tid} and {o['id']} share paths in wave {e['wave']}: {ov[0]} / {ov[1]}")


def _check_dep(by, tid, dep):
    """Raise PlanError when DEP cannot be a dependency of TID: unknown, the task itself, or a cycle."""
    if dep not in by or dep == tid:
        raise pf.PlanError(f"depends on unknown {dep}" if dep != tid else f"{tid} cannot depend on itself")
    if plan_insert.reaches(by, dep, tid):
        raise pf.PlanError(f"cycle: {dep} depends on {tid}")


def add_depends(d, ents, e, tid, spec):
    """edit-task --depends: add the named tasks to E's dependencies. Each must exist, not be the task itself and not depend on it (no cycle). A dependency in the same or a later wave moves the task (and the tasks that depend on it) to the wave after it, like `task --before`; a started task cannot move. -> [(task id, old wave, new wave)] of the tasks that moved."""
    if e is None:
        raise pf.PlanError(f"{tid} is not in TASKS.md")
    by = {x["id"]: x for x in ents}
    old = {x["id"]: x["wave"] for x in ents}
    for dep in (x if x.startswith("task-") else f"task-{x}" for x in pf.csv(spec)):
        _check_dep(by, tid, dep)
        if dep not in pf.written_depends(e):  # the bullet persists the explicit depends, not the old-form derived ones
            if dep not in e["depends"]:
                e["depends"] = [*e["depends"], dep]
            if "depends_written" in e:
                e["depends_written"] = [*e["depends_written"], dep]
    plan_insert.shift_waves(ents, pf.started_tasks(d))
    return [(x["id"], old[x["id"]], x["wave"]) for x in ents if x["wave"] != old[x["id"]]]


def _depends_report(d, ents, e, moved, had_deps):
    """-> the lines `edit-task --depends` prints: the dependencies now, the tasks moved to a later wave, the plan problems of moved tasks, and the notes a lead needs (dependency mode, a started task)."""
    out = [f"{e['id']} now depends on {', '.join(e['depends']) or 'nothing'}"]
    out += [f"{t} moved from wave {w0} to wave {w1}" for t, w0, w1 in moved]
    moved_ids = tuple(t for t, _w0, _w1 in moved)
    out += [p for p in plan_check_stage.check_stage(d)[1] if moved_ids and p.startswith(moved_ids)]
    if not had_deps:
        out.append(
            "note: no task had a dependency before, so the stage now runs in dependency mode (a stuck task no longer stops the stage; a task whose dependency is not merged is held)"
        )
    if e["id"] in pf.started_tasks(d):
        out.append(f"note: {e['id']} has started and keeps running; its next retry is held until the dependencies are merged")
    return out


def apply_fields(d, ents, e, tid, pairs, txt):
    """edit-task --field/--value: -> the task file text with every field set (an unknown field or a paths clash is a PlanError). The first `test` value replaces the first Test line; each further `test` value in the same call adds its own Test line."""
    seen_test = False
    pairs = list(pairs)
    old = txt
    for k, v in pairs:
        if k == "covers":  # the Covers line is written by plan_covers, not by set_task_field
            txt = plan_covers.set_covers_line(txt, v)
            continue
        if k not in pf.TASK_FIELDS:
            raise pf.PlanError(f"unknown field {k}: use {', '.join(pf.TASK_FIELDS)}")
        val = v
        if k == "paths":
            val = ", ".join(pf.csv(v))
            _check_new_paths(d, ents, e, tid, val)
        txt = pf.add_test_line(txt, val) if k == "test" and seen_test else pf.set_task_field(txt, tid, k, val)
        seen_test = seen_test or k == "test"
        if k == "title" and e:
            e["title"] = val
    given = {k for k, _ in pairs}
    if given & RECOMPUTED_BY:
        txt = _recompute(d, ents, e, tid, old, txt, given)
    return txt


def _recompute(d, ents, e, tid, old, txt, given):
    """After a done, test or also edit: Predicted paths and Affected tests are derived again from the new text (a --field paths or --field affected given in the same call is kept as written). A paths clash with a task of the same wave is a PlanError."""
    repo = plan_check_task.repo_of(d)
    if "paths" not in given:
        val = ", ".join(plan_derive.recomputed_paths(old, txt, repo))
        _check_new_paths(d, ents, e, tid, val)
        txt = pf.set_task_field(txt, tid, "paths", val)
    if "affected" not in given:
        txt = pf.set_task_field(txt, tid, "affected", plan_derive.recomputed_affected(old, pf.paths_in(txt), repo))
    return txt


def after_depends(d, ents, e, moved, had_deps, asked):
    """After an edit-task: rewrite the `Wave:` line of each moved task file, the `Depends:` line of the edited task, and, when --depends was given, print the report."""
    ids = {t for t, _w0, _w1 in moved}
    for x in (x for x in ents if x["id"] in ids):
        plan_insert.set_wave(d, x)
    if e:
        plan_insert.set_depends(d, e)
    if asked:
        print("\n".join(_depends_report(d, ents, e, moved, had_deps)))
