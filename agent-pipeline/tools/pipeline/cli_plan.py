"""Plan writer for architects: writes Plan.md / TASKS.md / task-N.md in the exact format orch.py and wave.py parse, and validates them.

    cs-plan plan-init --feature F --goal TEXT             Plan.md skeleton + phases/
    cs-plan phase --feature F --name N --goal G --done-when CMD [--depends A,B] --paths p1,p2 [--tasks N] [--after P | --before P]   append phase (or insert
        after phase P, or ahead of phase P, and renumber the later, unstarted ones), create phases/NN-name (paths must not overlap other phases)
    cs-plan phase-done --feature F --name N               mark a phase done
    cs-plan amend --feature F --phase P --note TEXT [--goal G] [--done-when CMD] [--paths p1,p2] [--depends A,B]   append the note to the phase goal ("Amended:
        "), replace the given fields of a not-done phase, then run the feature check (exit 2 on problems)
    cs-plan replan --feature F --phase P --note TEXT      back up the plan files of phase P (its task files, TASKS.md, GAPS.md) and note the lesson in the
        phase's plan-notes.md; the phase status stays, so the driver plans it again
    cs-plan acceptance --feature F --file P               replace the Acceptance checklist of the feature plan with the lines of P (only `- cmd:` and `- eyes:`
        lines; any other line refuses the file)
    cs-plan next-phase --feature F                        JSON of the first open phase whose depends are done
    cs-plan stage-init --stage S --goal G [--flags "ui docs"] [--pr-title "<type>(<area>): <what>"] [--archive]   TASKS.md skeleton (--archive moves a finished
        stage's folder aside first)
    cs-plan task --stage S --id N --title T [--paths p1,p2] [--also p1,p2] --test CMD --done TEXT [--depends N,M]
                 [--pattern file:line] [--affected "tests|none" (adds to the computed importer list)] [--turns 25]
                 [--type code|report|webtest|research] [--outputs p] [--inputs p,q] [--mode "p OCT"]...
                 task-N.md + TASKS.md entry + Graph (tasks with no depends between them must not share paths;
                     --mode repeats, one Mode: line per repo path with an octal mode)
    cs-plan manual-step --stage S --text TEXT [--depends task-M,ops-K]   add a manual step row (ops-N) to TASKS.md: the lead runs it, then `orch.py skip`;
        its dependents wait for it
    cs-plan edit-task --stage S --id N --depends M[,K]   add dependencies (no cycle; the task is held until they are
        merged)
    cs-plan task --stage S --before N --title T [--paths p1,p2] [--also p1,p2] --test CMD --done TEXT [--depends N,M]   insert a task ahead of task-N, also
        while the driver runs (see ORCHESTRATOR.md)
    cs-plan edit-task --stage S --id N --field F --value V [--field F2 --value V2]   replace fields of task-N.md (title paths pattern test done turns affected
        mode pinned); mode is "<repo-path> <octal>" and replaces the Mode line of that path, or adds one; TASKS.md kept in sync
    cs-plan check --stage S [--fix] | --feature F         `OK n tasks` or one problem per line, each marked [error] or [advisory] (exit 2); --fix first repairs
        the mechanical findings of the stage
    cs-plan dryrun --stage S                              run each task's `Dry run: <cmd>  # expect > N changes` in a temp worktree; exit 2 when a tool is a
        no-op
    cs-plan testrun --stage S                             run each task's `Test:` line once in a temp worktree of HEAD; exit 2 when no test matches or the
        command cannot run (a failing test is accepted)
    cs-plan run --feature F --prompt-file P [--model sonnet|opus] [--dry-run]   one architect session (default Sonnet, ESCALATE -> Opus; --model opus starts on
        Opus when known ahead), check, one rerun
Every command takes --dir (default .). --stage S = folder .work/S or .work/F/phases/NN-name. Exit 2 on invalid input.
"""

import argparse
import os
import re
import sys

from . import (
    cli_plan_batch,
    cli_plan_check,
    launcher_guard,
    plan_check,
    plan_check_feature,
    plan_check_notes,
    plan_check_stage,
    plan_check_task,
    plan_derive,
    plan_dryrun,
    plan_insert,
    plan_replan,
    plan_run_guard,
    plan_run_lock,
    plan_stage_finished,
    plan_syntax,
    plan_testrun,
    plan_ui,
    pr_mode,
)
from . import plan_files as pf
from .acceptance import checklist_lines
from .branches import dirty_block, red_base_block
from .cli_plan_check import cmd_check, cmd_rewave_removed
from .configuration import (
    BLOCKED_FILE,
    EXIT_BLOCKED,
    MODEL_HAIKU,
    MODEL_OPUS,
    MODEL_SONNET,
    OPEN_ASK_NOTICE,
    PLAN_FILE,
    REUSE_OPT,
    project,
)
from .fixer_hook import read_open_asks
from .plan_amend import amend_phase
from .plan_backup import backup_root_plan
from .plan_covers import check_pairs as check_covers_pairs
from .plan_phases import PHASE_PREFIX
from .plan_report import cmd_copy_input
from .plan_run import run
from .tasks import parse_tasks
from .util import default_dir, jprint, read_text, write_text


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
        ov = pf.overlap(paths, p["paths"])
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


def cmd_stage_init(a) -> int:
    d = pf.stage_dir(a)
    moved = plan_stage_finished.guard(d, a.archive)
    if moved:
        print(f"archived finished stage to {moved}")
    os.makedirs(d, exist_ok=True)
    pf.init_stage(d, a.stage, a.goal, a.flags, a.pr_title if pr_mode.has_origin(a) else "")  # no origin = no PR = no title
    return 0


def _insert(a):
    n, probs = plan_insert.insert_task(a)
    print("\n".join(probs) if probs else f"OK {n} tasks")
    return 2 if plan_check.errors_of(probs) else 0


def cmd_task(a) -> int:
    if not a.before and not a.id:
        raise pf.PlanError("task needs --id (or --before N)")
    d = pf.stage_dir(a)
    watched = bool(pf.started_tasks(d))  # a stage not yet started gets no stage-check notice
    before = _stage_errors(d) if watched else []
    if watched and a.before:  # a renumbering insert moves the ids the old errors name: compare them under the new ids
        before = _renamed(before, plan_insert.renumber_preview(d, a.before))
    rc = _insert(a) if a.before else _add_task(a)
    if watched:
        _notice_new_errors(before, _stage_errors(d))
    _notice_open_asks(d)
    return rc


def _renamed(lines, ren) -> list[str]:
    """LINES with each task id that REN maps (old -> new) replaced by its new id."""
    return [re.sub(r"task-\d+\b", lambda m: ren.get(m[0], m[0]), x) for x in lines] if ren else lines


def _stage_errors(d) -> list[str]:
    """The error lines of the stage check of D (warnings left out)."""
    return plan_check.errors_of(plan_check_stage.check_stage(d)[1])


def _notice_new_errors(before, after) -> None:
    """Print to stderr each error of AFTER that BEFORE did not have: a task that breaks the stage says so; old errors are not repeated."""
    for line in after:
        if line not in before:
            print(line, file=sys.stderr)


def _notice_open_asks(d) -> None:
    """Print one stderr line naming the driver's open asks of stage D; nothing when it has none."""
    if asks := read_open_asks(d):
        print(OPEN_ASK_NOTICE.format(asks=", ".join(asks)), file=sys.stderr)


OPS_ID = re.compile(r"^- (?:\[[ xX]\] )?(ops-\d+) manual:", re.M)


def _ops_ids(d) -> set:
    """The ids of the manual step rows of stage D's TASKS.md."""
    return set(OPS_ID.findall(read_text(pf.tasks_path(d))))


def _known_deps(a, ents, d):
    """--depends as ids: `task-N` (a bare N is task N) or `ops-N` (a manual step); an unknown one is a PlanError."""
    deps = [x if x.startswith(("task-", "ops-")) else f"task-{x}" for x in pf.csv(a.depends)]
    known = {e["id"] for e in ents} | _ops_ids(d)
    for dep in deps:
        if dep not in known:
            raise pf.PlanError(f"depends on unknown {dep}")
    return deps


def _check_room(d, ents):
    """Refuse the task when the tasks not yet started, this one included, would pass max_tasks."""
    began = pf.started_tasks(d)
    msg = plan_check_notes.limit_problem(d, len([e for e in ents if e["id"] not in began]) + 1)  # the new task is not started yet
    if msg:
        raise pf.PlanError(msg)


def _add_task(a):
    d = pf.stage_dir(a)
    if not os.path.exists(pf.tasks_path(d)):
        raise pf.PlanError(f"{pf.tasks_path(d)} missing: run stage-init first")
    tid = f"task-{int(a.id)}"
    if tid in pf.started_tasks(d):
        raise pf.PlanError(f"{tid} already started (orch.jsonl has a dispatch or skip for it): pick a free id")
    ents = [e for e in pf.read_entries(d) if e["id"] != tid]
    _check_room(d, ents)
    deps = _known_deps(a, ents, d)
    paths = plan_derive.task_paths(a, plan_check_task.repo_of(d))
    e = {"id": tid, "title": a.title, "owner": a.model, "review": a.model, "type": getattr(a, "type", "") or "", "depends": deps}
    plan_insert.link_new(ents, e, plan_insert.path_modes_of(paths), {x["id"]: pf.task_path_modes(d, x["id"]) for x in ents})
    a.affected = plan_derive.affected_value(a, paths)
    write_text(os.path.join(d, tid + ".md"), plan_derive.render_task(e, a, paths, project(a.dir)))
    pf.write_tasks(d, [*ents, e])
    plan_ui.mark_ui(d, paths, project(a.dir))
    return 0


def cmd_manual_step(a) -> int:
    """Add a manual step row `- ops-N manual: TEXT - depends: ...` to TASKS.md: a person does it, then `orch.py skip --step ops-N`."""
    d = pf.stage_dir(a)
    if not os.path.exists(pf.tasks_path(d)):
        raise pf.PlanError(f"{pf.tasks_path(d)} missing: run stage-init first")
    if not a.text.strip() or "\n" in a.text:
        raise pf.PlanError("manual-step needs --text on one line")
    nums = [int(x[4:]) for x in _ops_ids(d)]
    ops_id = f"ops-{max(nums, default=0) + 1}"
    ents = pf.read_entries(d)
    deps = _known_deps(a, ents, d)
    row = f"- {ops_id} manual: {a.text.strip()}" + (f" - depends: {','.join(deps)}" if deps else "")
    pf.write_tasks(d, ents, [row])
    print(ops_id)
    return 0


def _batch_args(a, i, t):
    return cli_plan_batch.batch_args(a, i, t, build)


def cmd_batch(a) -> int:
    return cli_plan_batch.cmd_batch(a, build, cmd_task)


def _check_edit_args(a):
    """edit-task needs --field/--value pairs of equal count, or --depends; none of them is an error."""
    if a.field and len(a.field) != len(a.value) or a.depends is None and not a.field:
        raise pf.PlanError("edit-task needs matching --field/--value pairs or --depends")
    check_covers_pairs(a.field, a.value)  # a bad covers value is refused before --field or --depends write anything


def cmd_edit_task(a) -> int:
    d = pf.stage_dir(a)
    tid = f"task-{int(a.id)}"
    f = os.path.join(d, tid + ".md")
    if not os.path.exists(f):
        raise pf.PlanError(f"unknown task {tid} in {d}")
    _check_edit_args(a)
    ents = pf.read_entries(d)
    e = next((x for x in ents if x["id"] == tid), None)
    had_deps = any(pf.written_depends(x) for x in ents)
    if a.depends:
        steps = [{"depends": [], **t} for t in parse_tasks(pf.tasks_path(d)) if "manual" in t]
        cli_plan_batch.add_depends(ents, e, tid, a.depends, steps)
    if e and a.depends == "":  # --depends "" clears the dependencies of the task (TASKS.md and its Depends line)
        e["depends"] = []
        e["depends_written"] = []
    write_text(f, cli_plan_batch.apply_fields(d, ents, e, tid, zip(a.field, a.value, strict=False), read_text(f)))
    if e:
        pf.write_tasks(d, ents)
    cli_plan_batch.after_depends(d, e, had_deps, a.depends is not None)
    return 0


def edit_task_fields(stage, d, n, fields, values) -> int:
    """The edit-task path for another command (orch retry --field/--value): task-N of STAGE in folder D gets the field/value pairs through cmd_edit_task."""
    return cmd_edit_task(argparse.Namespace(stage=stage, dir=d, id=n, field=fields, value=values, depends=None))


def cmd_amend(a) -> int:
    if not os.path.exists(pf.plan_path(a)):
        raise pf.PlanError(f"{PLAN_FILE} missing: run plan-init first")
    amend_phase(a, pf.read_phases(a))
    d = pf.feature_dir(a)
    n, probs = plan_check_feature.check_feature(a, d)
    return cli_plan_check.report_check(d, n, probs)


def cmd_acceptance(a) -> int:
    plan = pf.plan_path(a)
    if not os.path.exists(plan):
        raise pf.PlanError(f"{PLAN_FILE} missing: run plan-init first")
    lines = checklist_lines(read_text(a.file))
    write_text(plan, pf.checklist_with(read_text(plan), lines))
    return 0


def cmd_dryrun(a) -> int:
    d = pf.stage_dir(a)
    n, probs = plan_dryrun.dryrun_stage(d, plan_check_task.repo_of(d))
    print("\n".join(probs) if probs else f"OK {n} dry runs")
    return 2 if probs else 0


def cmd_testrun(a) -> int:
    d = pf.stage_dir(a)
    repo = plan_check_task.repo_of(d)
    n, probs = plan_testrun.testrun_stage(d, repo, sync_cmd=plan_testrun.sync_cmd_of(repo))
    print("\n".join(probs) if probs else f"OK {n} test lines")
    return 2 if probs else 0


def _blocked(a, msg):
    """Print MSG, write it to the feature's BLOCKED.md and -> the configured blocked exit code."""
    print(msg)
    write_text(os.path.join(pf.feature_dir(a), BLOCKED_FILE), msg + "\n")
    return EXIT_BLOCKED


def cmd_run(a) -> int:
    a.usage = plan_syntax.usage_text(build())  # the architect brief prints this syntax (plan_run.build_prompt)
    if msg := plan_run_guard.run_refusal(a):
        print(msg)
        return EXIT_BLOCKED
    if a.dry_run:
        return _run_checked(a)
    if msg := plan_run_lock.take(a.dir, a.feature):
        print(msg)
        return EXIT_BLOCKED
    try:
        return _run_checked(a)
    finally:
        plan_run_lock.release(a.dir)


def _run_checked(a) -> int:
    """The run of cmd_run once the refusals and the plan run lock are settled: the preflight, the guards and the plan."""
    _preflight_model()
    if msg := dirty_block(a):
        return _blocked(a, msg)
    if msg := red_base_block(a):
        return _blocked(a, msg)
    if not a.dry_run:
        plan_run_guard.move_earlier_run_files(a)
    rc = run(a)
    if rc == 0:  # a valid plan: the next step is the driver run, so name its launch form
        launcher_guard.announce(project(a.dir), a.feature, a.dry_run)
    return rc


def _preflight_model():
    from search.strata import preflight

    preflight()


class _RemovedWave(argparse.Action):
    """Hidden `task --wave W` (also a batch `wave` key): the option is gone, so it only refuses and names --depends."""

    def __call__(self, parser, _namespace, _values, _option_string=None):
        parser.error("--wave is removed: order the task with --depends N,M instead")


def build() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cs-plan", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(cmd, fn, **args) -> argparse.ArgumentParser:
        p = sub.add_parser(cmd)
        p.add_argument("--dir", default=default_dir())
        for k, v in args.items():
            p.add_argument("--" + k.replace("_", "-"), **({"required": True} if v is True else {"default": v}))
        p.set_defaults(fn=fn)
        return p

    add("plan-init", cmd_plan_init, feature=True, goal=True)
    add("phase", cmd_phase, feature=True, name=True, goal=True, done_when=True, depends="", paths=True, tasks=0, after="", before="")
    for act in sub.choices["phase"]._actions:
        if act.dest == "tasks":
            act.type = int
    add("phase-done", cmd_phase_done, feature=True, name=True)
    add("next-phase", cmd_next_phase, feature=True)
    stage_init = add("stage-init", cmd_stage_init, stage=True, goal=True, flags="", pr_title="")
    stage_init.add_argument("--archive", action="store_true", help="move a finished stage's folder to a dated sibling first")
    add(
        "task",
        cmd_task,
        stage=True,
        id="",
        before="",
        title=True,
        paths="",
        also="",
        test=True,
        done=True,
        model=MODEL_HAIKU,
        depends="",
        pattern="",
        affected="",
        turns=25,
        type="",
        outputs="",
        inputs="",
        covers="",
    )
    sub.choices["task"].add_argument("--wave", action=_RemovedWave, default=None, help=argparse.SUPPRESS)  # hidden: only refuses, see _RemovedWave
    for act in sub.choices["task"]._actions:
        if act.dest == "model":
            act.choices = [MODEL_HAIKU, MODEL_SONNET]
        if act.dest == "type":
            act.choices = list(pf.TASK_TYPES)
    sub.choices["task"].add_argument("--mode", action="append", default=[], help="path and octal mode, e.g. tools/run.sh 755; one Mode: line per path")
    add("batch", cmd_batch, stage=True, file=True)
    add("edit-task", cmd_edit_task, stage=True, id=True)
    add("manual-step", cmd_manual_step, stage=True, text=True, depends="")
    add("copy-input", cmd_copy_input, stage=True, src=True, dest=True)
    ep = sub.choices["edit-task"]
    ep.add_argument("--field", action="append", default=[])
    ep.add_argument("--value", action="append", default=[])
    ep.add_argument("--wave", action=_RemovedWave, default=None, help=argparse.SUPPRESS)  # hidden: only refuses, see _RemovedWave
    ep.add_argument(
        "--depends",
        default=None,  # None: not given; "": clear the dependencies
        help="add these tasks (N,M) to the task's dependencies (the task moves after them when needed): "
        "it is held until they are merged; an empty value clears them",
    )
    add("amend", cmd_amend, feature=True, phase=True, note=True, goal="", done_when="", paths="", depends="")
    add("replan", plan_replan.cmd_replan, feature=True, phase=True, note=True)
    add("acceptance", cmd_acceptance, feature=True, file=True)
    add("check", cmd_check, stage="", feature="")
    sub.choices["check"].add_argument("--fix", action="store_true", help="repair the mechanical findings of --stage first (plan_fix.fix_stage), then check")
    add("rewave", cmd_rewave_removed, stage="", id="")  # hidden: only refuses, see cmd_rewave_removed
    add("dryrun", cmd_dryrun, stage=True)
    add("testrun", cmd_testrun, stage=True)
    add("run", cmd_run, feature=True, prompt_file=True)
    sub.choices["run"].add_argument("--dry-run", action="store_true")
    sub.choices["run"].add_argument("--model", choices=[MODEL_SONNET, MODEL_OPUS], default=MODEL_SONNET)
    sub.choices["run"].add_argument("--allow-dirty", action="store_true")
    sub.choices["run"].add_argument(REUSE_OPT, action="store_true", help="run again in a feature folder that already holds a job")
    sub.choices["run"].add_argument(
        "--known-red",
        dest="known_red",
        action="append",
        default=[],
        metavar="TEST_ID_OR_GATE",
        help="a test id or a gate name that may fail on the base: a red base whose FAILED lines all match a given id (or start with it), "
        "or a failed gate named here without FAILED lines, is let through; each id or gate is logged to .notes/backlog.md",
    )
    return ap


def main(argv=None, session=None) -> int:
    a = build().parse_args(argv)
    a.session = session  # the session function of this run (see cli_wave.main)
    try:
        return a.fn(a)
    except pf.PlanError as e:
        print(f"plan: {e}", file=sys.stderr)
        return 2
