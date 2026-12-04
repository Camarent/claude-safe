"""Plan writer for architects: writes Plan.md / TASKS.md / task-N.md in the exact format orch.py and wave.py parse, and validates them.

    cs-plan plan-init --feature F --goal TEXT             Plan.md skeleton + phases/
    cs-plan phase --feature F --name N --goal G --done-when CMD [--depends A,B] --paths p1,p2 [--tasks N] [--after P | --before P]   append phase (or insert after phase P, or ahead of phase P, and renumber the later, unstarted ones), create phases/NN-name (paths must not overlap other phases)
    cs-plan phase-done --feature F --name N               mark a phase done
    cs-plan amend --feature F --phase P --note TEXT [--goal G] [--done-when CMD] [--paths p1,p2] [--depends A,B]   append the note to the phase goal ("Amended: "), replace the given fields of a not-done phase, then run the feature check (exit 2 on problems)
    cs-plan next-phase --feature F                        JSON of the first open phase whose depends are done
    cs-plan stage-init --stage S --goal G [--flags "ui docs"] [--pr-title "<type>(<area>): <what>"]   TASKS.md skeleton
    cs-plan task --stage S --id N --title T --paths p1,p2 --test CMD --done TEXT [--wave W] [--depends N,M]
                 [--pattern file:line] [--affected "tests|none"] [--turns 25]
                 [--type code|report|webtest|research] [--outputs p] [--inputs p,q]   task-N.md + TASKS.md entry + Graph (same-wave tasks must not share paths)
    cs-plan edit-task --stage S --id N --depends M[,K]   add dependencies (no cycle; the task moves to a later wave when needed); it is held until they are merged
    cs-plan task --stage S --before N --title T --paths p1,p2 --test CMD --done TEXT [--depends N,M]   insert a task ahead of task-N, also while waves run (see ORCHESTRATOR.md)
    cs-plan edit-task --stage S --id N --field F --value V [--field F2 --value V2]   replace fields of task-N.md (title paths pattern test done turns affected); TASKS.md kept in sync
    cs-plan check --stage S | --feature F                 `OK n tasks` or one problem per line (exit 2)
    cs-plan dryrun --stage S                              run each task's `Dry run: <cmd>  # expect > N changes` in a temp worktree; exit 2 when a tool is a no-op
    cs-plan testrun --stage S                             run each task's `Test:` line once in a temp worktree of HEAD; exit 2 when no test matches or the command cannot run (a failing test is accepted)
    cs-plan run --feature F --prompt-file P [--model sonnet|opus] [--dry-run]   one architect session (default Sonnet, ESCALATE -> Opus; --model opus starts on Opus when known ahead), check, one rerun
Every command takes --dir (default .). --stage S = folder .work/S or .work/F/phases/NN-name. Exit 2 on invalid input.
"""

import argparse
import io
import json
import os
import sys
from contextlib import redirect_stderr

from . import affected, plan_check, plan_dryrun, plan_insert, plan_testrun, pr_mode
from . import plan_files as pf
from .branches import dirty_block, red_base_block
from .configuration import AFFECTED_SOURCE_ROOT, BLOCKED_FILE, EXIT_BLOCKED, MODEL_HAIKU, MODEL_OPUS, MODEL_SONNET, project
from .plan_amend import amend_phase
from .plan_run import run
from .util import default_dir, jprint, read_text, write_text


def cmd_plan_init(a) -> int:
    pf.init_plan(a)
    return 0


def _validate_phase_args(a, phases):
    """Raise PlanError for a bad `phase` request; return the `--before` phase ref (or None)."""
    if not os.path.exists(pf.plan_path(a)):
        raise pf.PlanError("Plan.md missing: run plan-init first")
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
        ov = pf.overlap(paths, p["paths"])
        if ov and not pf.phases_ordered([*phases, probe], a.name, p["dir"]):
            raise pf.PlanError(f"paths overlap with phase {p['dir']}: {ov[0]} / {ov[1]}")


def _new_phase(a, phases, paths, deps):
    """The phase record; numbered `NN-name` unless placed with --after/--before."""
    nn = max([int(p["dir"][:2]) for p in phases] or [0]) + 1
    return {
        "dir": a.name if (a.after or a.before) else f"{nn:02d}-{a.name}",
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


def cmd_stage_init(a) -> int:
    d = pf.stage_dir(a)
    os.makedirs(d, exist_ok=True)
    pf.init_stage(d, a.stage, a.goal, a.flags, a.pr_title if pr_mode.has_origin(a) else "")  # no origin = no PR = no title
    return 0


def _insert(a):
    n, probs = plan_insert.insert_task(a)
    print("\n".join(probs) if probs else f"OK {n} tasks")
    return 2 if plan_check.errors_of(probs) else 0


def cmd_task(a) -> int:
    if a.before:
        return _insert(a)
    if not a.id:
        raise pf.PlanError("task needs --id (or --before N)")
    return _add_task(a)


def _known_deps(a, ents):
    """--depends as task ids; an unknown one is a PlanError."""
    deps = [x if x.startswith("task-") else f"task-{x}" for x in pf.csv(a.depends)]
    known = {e["id"] for e in ents}
    for dep in deps:
        if dep not in known:
            raise pf.PlanError(f"depends on unknown {dep}")
    return deps


def _affected_value(a, paths) -> str:
    """The `Affected tests:` value: --affected when given; else the test files that import the predicted paths (affected.importers over the repo's AFFECTED_SOURCE_ROOT)."""
    if a.affected:
        return a.affected
    root = os.path.join(a.dir, AFFECTED_SOURCE_ROOT)
    return ",".join(affected.importers([os.path.join(a.dir, p) for p in paths], os.path.join(root, "tests"), root))


def _check_room(d, ents):
    """Refuse the task when the tasks not yet started, this one included, would pass max_tasks."""
    began = pf.started_tasks(d)
    msg = plan_check.limit_problem(d, len([e for e in ents if e["id"] not in began]) + 1)  # the new task is not started yet
    if msg:
        raise pf.PlanError(msg)


def _check_wave(d, tid, ents, wave, paths):
    """Refuse the task when another task of the same wave shares a path with it (the rule of plan check)."""
    new_modes = pf.path_modes(f"{pf.TASK_FIELDS['paths']}{', '.join(paths)}")
    for e in ents:
        ov = e["wave"] == wave and pf.wave_conflict(new_modes, pf.task_path_modes(d, e["id"]))  # a shared `(rows)` file is fine
        if ov:
            raise pf.PlanError(f"{tid} and {e['id']} share paths in wave {wave}: {ov[0]} / {ov[1]}")


def _add_task(a):
    d, paths = pf.stage_dir(a), pf.csv(a.paths)
    if not os.path.exists(pf.tasks_path(d)):
        raise pf.PlanError(f"{pf.tasks_path(d)} missing: run stage-init first")
    tid = f"task-{int(a.id)}"
    if tid in pf.started_tasks(d):
        raise pf.PlanError(f"{tid} already started (orch.jsonl has a dispatch or skip for it): pick a free id")
    ents = [e for e in pf.read_entries(d) if e["id"] != tid]
    _check_room(d, ents)
    deps = _known_deps(a, ents)
    by_id = {e["id"]: e for e in ents}
    wave = a.wave or max([by_id[x]["wave"] for x in deps] or [0]) + 1
    _check_wave(d, tid, ents, wave, paths)
    e = {"id": tid, "title": a.title, "owner": a.model, "wave": wave, "review": a.model, "type": getattr(a, "type", "") or "", "depends": deps}
    a.affected = _affected_value(a, paths)
    write_text(os.path.join(d, tid + ".md"), pf.render_task(e, a, paths, project(a.dir)))
    pf.write_tasks(d, [*ents, e])
    pf.mark_ui(d, paths, project(a.dir))
    return 0


def _batch_args(a, i, t):
    """-> the parsed `task` arguments of batch entry I (the same parser as `cs-plan task`). An argument error is a PlanError."""
    if not isinstance(t, dict) or not {"before", "stage", "dir"}.isdisjoint(t):
        raise pf.PlanError(f"task #{i} must be a JSON object without `before`, `stage` or `dir`")
    argv = ["task", f"--stage={a.stage}", f"--dir={a.dir}"]
    for k, v in t.items():
        argv.append(f"--{k.replace('_', '-')}={','.join(map(str, v)) if isinstance(v, list) else v}")
    err = io.StringIO()
    try:
        with redirect_stderr(err):
            args = build().parse_args(argv)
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


def cmd_batch(a) -> int:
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
    parsed = [_batch_args(a, i, t) for i, t in enumerate(tasks, 1)]
    d = pf.stage_dir(a)
    snap = _snapshot(d)
    for i, b in enumerate(parsed, 1):
        try:
            cmd_task(b)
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
    if plan_insert._reaches(by, dep, tid):
        raise pf.PlanError(f"cycle: {dep} depends on {tid}")


def _add_depends(d, ents, e, tid, spec):
    """edit-task --depends: add the named tasks to E's dependencies. Each must exist, not be the task itself and not depend on it (no cycle). A dependency in the same or a later wave moves the task (and the tasks that depend on it) to the wave after it, like `task --before`; a started task cannot move. -> [(task id, old wave, new wave)] of the tasks that moved."""
    if e is None:
        raise pf.PlanError(f"{tid} is not in TASKS.md")
    by = {x["id"]: x for x in ents}
    old = {x["id"]: x["wave"] for x in ents}
    for dep in (x if x.startswith("task-") else f"task-{x}" for x in pf.csv(spec)):
        _check_dep(by, tid, dep)
        if dep not in e["depends"]:
            e["depends"] = [*e["depends"], dep]
    plan_insert._shift_waves(ents, pf.started_tasks(d))
    return [(x["id"], old[x["id"]], x["wave"]) for x in ents if x["wave"] != old[x["id"]]]


def _depends_report(d, ents, e, moved, had_deps):
    """-> the lines `edit-task --depends` prints: the dependencies now, the tasks moved to a later wave, the plan problems of moved tasks, and the notes a lead needs (dependency mode, a started task)."""
    out = [f"{e['id']} now depends on {', '.join(e['depends']) or 'nothing'}"]
    out += [f"{t} moved from wave {w0} to wave {w1}" for t, w0, w1 in moved]
    moved_ids = tuple(t for t, _w0, _w1 in moved)
    out += [p for p in plan_check.check_stage(d)[1] if moved_ids and p.startswith(moved_ids)]
    if not had_deps:
        out.append(
            "note: no task had a dependency before, so the stage now runs in dependency mode (a stuck task no longer stops the stage; a task whose dependency is not merged is held)"
        )
    if e["id"] in pf.started_tasks(d):
        out.append(f"note: {e['id']} has started and keeps running; its next retry is held until the dependencies are merged")
    return out


def _apply_fields(d, ents, e, tid, pairs, txt):
    """edit-task --field/--value: -> the task file text with every field set (an unknown field or a paths clash is a PlanError). The first `test` value replaces the first Test line; each further `test` value in the same call adds its own Test line."""
    seen_test = False
    for k, v in pairs:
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
    return txt


def _after_depends(d, ents, e, moved, had_deps, asked):
    """After an edit-task: rewrite the `Wave:` line of each moved task file, the `Depends:` line of the edited task, and, when --depends was given, print the report."""
    ids = {t for t, _w0, _w1 in moved}
    for x in (x for x in ents if x["id"] in ids):
        plan_insert._set_wave(d, x)
    if e:
        plan_insert._set_depends(d, e)
    if asked:
        print("\n".join(_depends_report(d, ents, e, moved, had_deps)))


def _check_edit_args(a):
    """edit-task needs --field/--value pairs of equal count, or --depends, or both missing is an error."""
    if a.field and len(a.field) != len(a.value) or a.depends is None and not a.field:
        raise pf.PlanError("edit-task needs matching --field/--value pairs or --depends")


def cmd_edit_task(a) -> int:
    d = pf.stage_dir(a)
    tid = f"task-{int(a.id)}"
    f = os.path.join(d, tid + ".md")
    if not os.path.exists(f):
        raise pf.PlanError(f"unknown task {tid} in {d}")
    _check_edit_args(a)
    ents = pf.read_entries(d)
    e = next((x for x in ents if x["id"] == tid), None)
    had_deps = any(x["depends"] for x in ents)
    moved = _add_depends(d, ents, e, tid, a.depends) if a.depends else []
    if e and a.depends == "":  # --depends "" clears the dependencies of the task (TASKS.md and its Depends line)
        e["depends"] = []
    write_text(f, _apply_fields(d, ents, e, tid, zip(a.field, a.value, strict=False), read_text(f)))
    if e:
        pf.write_tasks(d, ents)
    _after_depends(d, ents, e, moved, had_deps, a.depends is not None)
    return 0


def _report_check(d, n, probs):
    """Print the check of folder D (n tasks, problems) and -> exit code 2 on an error."""
    probs = [*probs, *plan_check.request_problems(d), *plan_check.ci_drift_warnings(d)]
    print("\n".join(probs) if probs else f"OK {n} tasks")
    return 2 if plan_check.errors_of(probs) else 0


def cmd_check(a) -> int:
    if bool(a.stage) == bool(a.feature):
        raise pf.PlanError("check needs exactly one of --stage / --feature")
    d = pf.stage_dir(a) if a.stage else pf.feature_dir(a)
    n, probs = plan_check.check_stage(d) if a.stage else plan_check.check_feature(a, d)
    return _report_check(d, n, probs)


def cmd_amend(a) -> int:
    if not os.path.exists(pf.plan_path(a)):
        raise pf.PlanError("Plan.md missing: run plan-init first")
    amend_phase(a, pf.read_phases(a))
    d = pf.feature_dir(a)
    n, probs = plan_check.check_feature(a, d)
    return _report_check(d, n, probs)


def cmd_dryrun(a) -> int:
    d = pf.stage_dir(a)
    n, probs = plan_dryrun.dryrun_stage(d, plan_check.repo_of(d))
    print("\n".join(probs) if probs else f"OK {n} dry runs")
    return 2 if probs else 0


def cmd_testrun(a) -> int:
    d = pf.stage_dir(a)
    n, probs = plan_testrun.testrun_stage(d, plan_check.repo_of(d))
    print("\n".join(probs) if probs else f"OK {n} test lines")
    return 2 if probs else 0


def _blocked(a, msg):
    """Print MSG, write it to the feature's BLOCKED.md and -> the configured blocked exit code."""
    print(msg)
    write_text(os.path.join(pf.feature_dir(a), BLOCKED_FILE), msg + "\n")
    return EXIT_BLOCKED


def cmd_run(a) -> int:
    _preflight_model()
    if msg := dirty_block(a):
        return _blocked(a, msg)
    if msg := red_base_block(a):
        return _blocked(a, msg)
    return run(a)


def _preflight_model():
    from search.strata import preflight

    preflight()


def build() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cs-plan", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(cmd, fn, **args) -> None:
        p = sub.add_parser(cmd)
        p.add_argument("--dir", default=default_dir())
        for k, v in args.items():
            p.add_argument("--" + k.replace("_", "-"), **({"required": True} if v is True else {"default": v}))
        p.set_defaults(fn=fn)

    add("plan-init", cmd_plan_init, feature=True, goal=True)
    add("phase", cmd_phase, feature=True, name=True, goal=True, done_when=True, depends="", paths=True, tasks=0, after="", before="")
    for act in sub.choices["phase"]._actions:
        if act.dest == "tasks":
            act.type = int
    add("phase-done", cmd_phase_done, feature=True, name=True)
    add("next-phase", cmd_next_phase, feature=True)
    add("stage-init", cmd_stage_init, stage=True, goal=True, flags="", pr_title="")
    add(
        "task",
        cmd_task,
        stage=True,
        id="",
        before="",
        title=True,
        paths=True,
        test=True,
        done=True,
        model=MODEL_HAIKU,
        wave=None,
        depends="",
        do_not_touch="",
        pattern="",
        affected="",
        turns=25,
        type="",
        outputs="",
        inputs="",
    )
    for act in sub.choices["task"]._actions:
        if act.dest == "wave":
            act.type = int
        if act.dest == "model":
            act.choices = [MODEL_HAIKU, MODEL_SONNET]
        if act.dest == "type":
            act.choices = list(pf.TASK_TYPES)
    add("batch", cmd_batch, stage=True, file=True)
    add("edit-task", cmd_edit_task, stage=True, id=True)
    ep = sub.choices["edit-task"]
    ep.add_argument("--field", action="append", default=[])
    ep.add_argument("--value", action="append", default=[])
    ep.add_argument(
        "--depends",
        default=None,  # None: not given; "": clear the dependencies
        help="add these tasks (N,M) to the task's dependencies (the task moves to the wave after them when needed): it is held until they are merged; an empty value clears them",
    )
    add("amend", cmd_amend, feature=True, phase=True, note=True, goal="", done_when="", paths="", depends="")
    add("check", cmd_check, stage="", feature="")
    add("dryrun", cmd_dryrun, stage=True)
    add("testrun", cmd_testrun, stage=True)
    add("run", cmd_run, feature=True, prompt_file=True)
    sub.choices["run"].add_argument("--dry-run", action="store_true")
    sub.choices["run"].add_argument("--model", choices=[MODEL_SONNET, MODEL_OPUS], default=MODEL_SONNET)
    sub.choices["run"].add_argument("--allow-dirty", action="store_true")
    return ap


def main(argv=None, session=None) -> int:
    a = build().parse_args(argv)
    a.session = session  # the session function of this run (see cli_wave.main)
    try:
        return a.fn(a)
    except pf.PlanError as e:
        print(f"plan: {e}", file=sys.stderr)
        return 2
