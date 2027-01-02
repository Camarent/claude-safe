"""plan.py cli, the batch command and the edit-task dependency helpers: `batch` parses every JSON task entry first, then adds them through the `task` command and rolls the stage dir back on failure; the helpers of `edit-task` check new paths, add dependencies, and print their report. pipeline.cli_plan re-exports these names."""

import argparse
import functools
import io
import json
import os
import re
from contextlib import redirect_stderr
from typing import Any

from . import plan_check_task, plan_covers, plan_derive, plan_insert, plan_rows
from . import plan_files as pf
from .configuration import TASKS_FILE, project
from .configuration.planning import RESEARCH_TYPE
from .plan_edges import test_commands
from .plan_pins import with_pins
from .plan_refusal import all_of, refuse, told
from .plan_task_fields import field_key, replace_test_lines
from .stagedir import workspace_of
from .util import read_text

RECOMPUTED_BY = frozenset({"done", "test", "also"})  # an edit of one of these fields derives Predicted paths and Affected tests again
CRITERION_RE = re.compile(r"C\d+:")  # a Done item that has its number already


def dep_ids(spec) -> list[str]:
    """-> the ids of the csv SPEC: `task-N` (a bare N is task N) or `ops-N` (a manual step)."""
    return [x if x.startswith(("task-", "ops-")) else f"task-{x}" for x in pf.csv(spec)]


def _task_options(parser) -> dict[str, argparse.Action]:
    """-> {name: option} of `cs-plan task`, without the help option."""
    commands = next(act for act in parser._actions if isinstance(act, argparse._SubParsersAction)).choices
    return {act.dest: act for act in commands["task"]._actions if not isinstance(act, argparse._HelpAction)}


def _option_name(key, options) -> str:
    """-> the name in OPTIONS that the entry key KEY means: the name, a label of the task file (`Predicted paths`) or a start that only one name has;
    '' for none."""
    name = field_key(str(key)).replace("-", "_").lower()
    starts = [x for x in options if x.startswith(name)]
    return name if name in options else starts[0] if len(starts) == 1 else ""


def _option_values(name, value) -> list[str]:
    """-> the values of option NAME for the entry value VALUE: of a list, `mode` gives one each, `test` one line each, `done` numbered
    criteria, any other name one csv value."""
    if not isinstance(value, list):
        return [str(value)]
    items = [str(x) for x in value]
    if name == "mode":
        return items
    if name == "done" and len(items) > 1:
        return ["\n".join(x if CRITERION_RE.match(x) else f"C{n}: {x}" for n, x in enumerate(items, 1))]
    return [("\n" if name in ("test", "done") else ",").join(items)]


def _missing(given, options) -> list[str]:
    """-> the OPTIONS an entry with the values GIVEN still has to name; only a research task goes without a test."""
    required = {name for name, act in options.items() if act.required and name != "stage"}
    if given.get("type") != RESEARCH_TYPE:
        required.add("test")
    return [name for name in options if name in required and name not in given]


def _entry_problems(named, options) -> list[str]:
    """-> what is wrong with the options NAMED of one entry (key -> (option name, value)) before any of them is parsed."""
    given = {name: value for name, value in named.values() if name}
    unknown = [str(key) for key, (name, _) in named.items() if not name]
    missing = _missing(given, options)
    problems = [f"unknown {', '.join(unknown)}"] if unknown else []
    problems += [f"missing {', '.join(missing)}"] if missing else []
    for name, value in given.items():
        if (choices := options[name].choices) and str(value) not in choices:
            problems.append(f"{name} {value!r} is none of {', '.join(map(str, choices))}")
    return problems


def batch_args(a, i, t, parser):
    """-> the parsed `task` arguments of batch entry I (the same parser as `cs-plan task`). One PlanError names every argument error of the entry."""
    if not isinstance(t, dict) or not {"before", "stage", "dir"}.isdisjoint(t):
        raise pf.PlanError(told(f"task #{i} must be a JSON object without `before`, `stage` or `dir`", "entry"))
    built = parser()
    options = _task_options(built)
    named = {key: (_option_name(key, options), value) for key, value in t.items() if value is not None}
    refuse(told(f"task #{i} has invalid arguments: {problem}", "entry") for problem in _entry_problems(named, options))
    argv = ["task", f"--stage={a.stage}", f"--dir={a.dir}"]
    argv += [f"--{name.replace('_', '-')}={x}" for name, value in named.values() for x in _option_values(name, value)]
    err = io.StringIO()
    try:
        with redirect_stderr(err):
            args = built.parse_args(argv)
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


def _entries(path) -> list:
    """-> the JSON list of the batch file PATH; a PlanError when it cannot be read or holds no list."""
    try:
        text = read_text(path, None)  # None for a missing file
    except OSError as e:
        raise pf.PlanError(f"cannot read {path}: {e.strerror or e}") from None
    if text is None:
        raise pf.PlanError(f"cannot read {path}: no such file")
    try:
        tasks = json.loads(text)
    except ValueError as e:
        raise pf.PlanError(f"{path} is not valid JSON: {e}") from None
    if not isinstance(tasks, list):
        raise pf.PlanError(told(f"{path} must hold a JSON list of tasks", "entry"))
    return tasks


def _take_over(d, parsed) -> None:
    """Give each of PARSED that has no id, but the title of a task of stage folder D that has not started, the number of that task: a batch that is sent again
    after a correction replaces its tasks."""
    began = pf.started_tasks(d)
    titles = {read_text(os.path.join(d, f"{tid}.md")).partition("\n")[0]: tid for tid in pf.task_file_ids(d) if tid not in began}
    held = {head.removeprefix(f"# {tid}: "): tid for head, tid in titles.items()}
    for b in parsed:
        if not b.id and (tid := held.pop(b.title, "")):
            b.id = tid.removeprefix("task-")


def _without(d, ids) -> list[str]:
    """Take the rows of IDS that stage folder D has out of TASKS.md, so that an entry which replaces one is ordered anew. -> the ids that had a row."""
    ents = plan_rows.entries_to_write(d)
    replaced = [e["id"] for e in ents if e["id"] in ids - pf.started_tasks(d)]
    if replaced:
        pf.write_tasks(d, [e for e in ents if e["id"] not in replaced])
    return replaced


def _number(d, parsed) -> list[str]:
    """Give each of PARSED that has no id the next free number of stage folder D, in file order. -> those ids. A PlanError when two entries have one id."""
    top, new, seen = pf.next_task_number(d) - 1, [], dict[int, int]()
    clashes = []
    for i, b in enumerate(parsed, 1):
        number = int(b.id) if b.id else top + 1
        if not b.id:
            new.append(f"task-{number}")
        if number in seen:
            clashes.append(f"task #{i} has the id {number} of task #{seen[number]}")
        seen[number], b.id, top = i, str(number), max(top, number)
    refuse(clashes)
    return new


def _in_order(parsed) -> list[tuple[int, Any]]:
    """-> (place in the file, entry) of PARSED, each one after the entries it depends on and else in file order. A PlanError names a cycle."""
    waits = {f"task-{int(b.id)}": (i, b, dep_ids(b.depends)) for i, b in enumerate(parsed, 1)}
    out: list[tuple[int, Any]] = []
    while waits:
        ready = next((tid for tid, (_, _, deps) in waits.items() if all(x not in waits or x == tid for x in deps)), None)
        if ready is None:
            raise pf.PlanError(told(f"cycle: {' waits for '.join(_cycle({tid: deps for tid, (_, _, deps) in waits.items()}))}", "cycle"))
        out.append(waits.pop(ready)[:2])
    return out


def _cycle(waits) -> list[str]:
    """-> the ids of one cycle of WAITS (id -> the ids it waits for, each id waits for one of them), the first one again at the end."""
    walk = [next(iter(waits))]
    while walk[-1] not in walk[:-1]:
        walk.append(next(x for x in waits[walk[-1]] if x in waits and x != walk[-1]))
    return walk[walk.index(walk[-1]) :]


def _add_all(entries, run_task) -> list[str]:
    """Add each of ENTRIES with RUN_TASK, also after one was refused (its dependents then go without that edge). -> what was refused."""
    problems, refused = [], set[str]()
    for i, b in entries:
        b.depends = ",".join(x for x in dep_ids(b.depends) if x not in refused)
        try:
            run_task(b)
        except pf.PlanError as e:
            refused.add(f"task-{int(b.id)}")
            problems += [f"task #{i} failed, none added: {line}" for line in str(e).splitlines()]
    return problems


def cmd_batch(a, parser, run_task) -> int:
    """`batch --stage S --file tasks.json`: add every task of the JSON list through `cs-plan task`, a task after the ones it depends on. One answer names
    what is wrong in every entry; then none is added."""
    steps = [functools.partial(batch_args, a, i, t, parser) for i, t in enumerate(_entries(a.file), 1)]
    parsed = all_of(*steps)
    d = pf.stage_dir(a)
    if not os.path.exists(pf.tasks_path(d)):
        raise pf.PlanError(told(f"{pf.tasks_path(d)} missing: run stage-init first", "no-stage"))
    _take_over(d, parsed)
    new = _number(d, parsed)
    entries, snap = _in_order(parsed), _snapshot(d)
    try:
        replaced = _without(d, {f"task-{int(b.id)}" for b in parsed})
        refuse(_add_all(entries, run_task))
    except BaseException:  # an OSError or any other failure midway must not leave earlier tasks behind
        _restore(d, snap)
        raise
    for tid in new:
        print(f"added as {tid}")
    if replaced:
        print(f"replaced {', '.join(replaced)}")
    print(f"OK {len(parsed)} tasks")
    return 0


def _check_new_paths(d, ents, e, tid, v):
    """A paths edit orders TID with each task that shares a path and has no depends path to it (the rule `task` orders tasks by): the later id waits for the
    earlier one, or the one that has not started for the one that has. A PlanError when both have started."""
    if e is None:
        return
    by, began = {x["id"]: x for x in ents}, pf.started_tasks(d)
    old = {x["id"]: pf.task_path_modes(d, x["id"]) for x in ents if x["id"] != tid}
    found = plan_insert.overlaps(by, tid, pf.path_modes(f"{pf.TASK_FIELDS['paths']}{v}"), old, test_commands(workspace_of(d)))
    if both := [(o, pair) for o, pair in found if {tid, o} <= began]:
        refuse(f"{tid} and {o} share paths with no depends path between them, and both have started: {m1} / {m2}" for o, (m1, m2) in both)
    for o, (m1, m2) in found:
        if plan_insert.unordered(by, tid, o):  # an edge made above may have ordered them already
            first, later = sorted((tid, o), key=lambda t: (t not in began, int(t[5:])))
            plan_insert.add_dep(by[later], first)
            print(f"note: {later} now depends on {first}: they share {m1} / {m2}")


def _check_dep(by, tid, dep):
    """Raise PlanError when DEP cannot be a dependency of TID: unknown, the task itself, or a cycle."""
    if dep == tid:
        raise pf.PlanError(f"{tid} cannot depend on itself")
    if dep not in by:
        raise pf.PlanError(told(f"depends on unknown {dep}", "unknown-depends"))
    if plan_insert.reaches(by, dep, tid):
        raise pf.PlanError(told(f"cycle: {dep} depends on {tid}", "cycle"))


def add_depends(ents, e, tid, spec, ops=()) -> None:
    """edit-task --depends: add the named tasks and manual steps (OPS, their entries) to E's dependencies. Each must exist, not be the task itself and not depend on it (no cycle). A started task keeps running: the note of _depends_report says its next retry is held."""
    if e is None:
        raise pf.PlanError(f"{tid} is not in {TASKS_FILE}")
    by = {x["id"]: x for x in [*ents, *ops]}  # the steps are part of the graph, so a cycle through one is seen
    deps = dep_ids(spec)
    all_of(*(functools.partial(_check_dep, by, tid, dep) for dep in deps))
    for dep in deps:
        if dep not in pf.written_depends(e):  # the bullet persists the explicit depends, not the old-form derived ones
            if dep not in e["depends"]:
                e["depends"] = [*e["depends"], dep]
            if "depends_written" in e:
                e["depends_written"] = [*e["depends_written"], dep]


def _depends_report(d, e, had_deps):
    """-> the lines `edit-task --depends` prints: the dependencies now, the plan notes a lead needs (dependency mode, a started task)."""
    out = [f"{e['id']} now depends on {', '.join(e['depends']) or 'nothing'}"]
    if not had_deps:
        out.append(
            "note: no task had a dependency before, so the stage now runs in dependency mode (a stuck task no longer stops the stage; a task whose dependency is not merged is held)"
        )
    if e["id"] in pf.started_tasks(d):
        out.append(f"note: {e['id']} has started and keeps running; its next retry is held until the dependencies are merged")
    return out


def _known_fields(pairs) -> list[tuple[str, Any]]:
    """-> PAIRS with each field under its name. One PlanError names every field that is none."""
    named = [(pf.field_key(k), v) for k, v in pairs]
    if unknown := [k for k, _ in named if k not in pf.TASK_FIELDS and k != "covers"]:
        raise pf.PlanError(told(f"unknown field {', '.join(unknown)}: use {', '.join([*pf.TASK_FIELDS, 'covers'])}", "unknown-field"))
    return named


def apply_fields(d, ents, e, tid, pairs, txt):
    """edit-task --field/--value: -> the task file text with every field set (one PlanError names every unknown field). The first `test` value replaces the
    Test lines; each further `test` value in the same call adds its own Test line."""
    seen_test = False
    pairs = _known_fields(pairs)
    old = txt
    for k, v in pairs:
        if k == "covers":  # the Covers line is written by plan_covers, not by set_task_field
            txt = plan_covers.set_covers_line(txt, v)
            continue
        val = v
        if k == "paths":
            val = ", ".join(pf.csv(v))
            _check_new_paths(d, ents, e, tid, val)
        if k == "test" and not seen_test:
            txt = replace_test_lines(txt, val, keep_one=pf.task_type(txt) != RESEARCH_TYPE)
        else:
            txt = pf.add_test_line(txt, val) if k == "test" else pf.set_task_field(txt, tid, k, val)
        seen_test = seen_test or k == "test"
        if k == "title" and e:
            e["title"] = val
    given = {k for k, _ in pairs}
    if given & RECOMPUTED_BY:
        txt = _recompute(d, ents, e, tid, old, txt, given)
    if not given & (RECOMPUTED_BY | {"paths"}):
        return txt
    return with_pins(plan_derive.with_ui(old, txt, project(workspace_of(d))), tid, plan_check_task.repo_of(d))


def _recompute(d, ents, e, tid, old, txt, given):
    """After a done, test or also edit: Predicted paths and Affected tests are derived again from the new text (a --field paths or --field affected given in the same call is kept as written)."""
    repo = plan_check_task.repo_of(d)
    if "paths" not in given:
        val = ", ".join(plan_derive.recomputed_paths(old, txt, repo))
        _check_new_paths(d, ents, e, tid, val)
        txt = pf.set_task_field(txt, tid, "paths", val)
    if "affected" not in given:
        txt = pf.set_task_field(txt, tid, "affected", plan_derive.recomputed_affected(old, pf.paths_in(txt), repo))
    return txt


def after_depends(d, e, had_deps, asked):
    """After an edit-task: when --depends was given, print the report of the edited task E."""
    if asked:
        print("\n".join(_depends_report(d, e, had_deps)))
