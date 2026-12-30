"""Convert a single-stage plan (the root TASKS.md and task-N.md of a feature folder) into phases: cut the tasks into NN-name phase folders and write Plan.md."""

import os
import re

from .configuration import ACCEPTANCE_NONE_TAG, PHASES_DIR, project
from .configuration.limits import PHASE_CONVERT_MIN_TASKS
from .plan_files import checklist_items, checklist_with, depth_of, task_paths, tasks_path, write_tasks
from .plan_limit_rule import in_phase_dir
from .plan_phases import PlanError, feature_dir, plan_path, write_phases
from .plan_rows import entries_to_write
from .plan_testcmd import test_command_hint, test_values
from .util import read_text, write_text

NONE_REASON = "converted from a single-stage plan"  # reason of the Plan.md checklist line the converted plan gets
TASK_PREFIX = "task-"  # the id prefix of a task: `task-N`
DEPENDS_PREFIX = "Depends:"  # the label of a task file's Depends line
PHASES_HEADING = "## Phases"  # the Plan.md heading under which the phase table starts
PLAN_TITLE = "# Plan: "  # the Plan.md title line before the feature name
PHASE_TAG = "-tasks-"  # the middle of a phase folder name `NN-tasks-FIRST-LAST`
DEPENDS_LINE = re.compile(rf"^{re.escape(DEPENDS_PREFIX)}[ \t]*(.*)$\n?", re.M)  # a task file's Depends line, with its newline
TASK_ID = re.compile(rf"{re.escape(TASK_PREFIX)}\d+")


def _num(e) -> int:
    """The number of a task id `task-N`: the sort key of the tasks."""
    return int(e["id"][len(TASK_PREFIX) :])


def _split(members, cap) -> list[list[dict]]:
    """MEMBERS cut into runs of at most CAP tasks, in order."""
    return [members[i : i + cap] for i in range(0, len(members), cap)]


def _size(units) -> int:
    """The number of tasks in UNITS."""
    return sum(len(u) for u in units)


def _greedy(units, cap) -> list[list[list[dict]]]:
    """Pack UNITS (each one kept whole) in order into chunks of at most CAP tasks; a unit that does not fit starts a new chunk. -> the chunks, each a list of units."""
    chunks: list[list[list[dict]]] = []
    cur: list[list[dict]] = []
    for unit in units:
        if cur and _size(cur) + len(unit) > cap:
            chunks.append(cur)
            cur = []
        cur = [*cur, unit]
    if cur:
        chunks.append(cur)
    return chunks


def _path_groups(ents, paths_of) -> list[list[dict]]:
    """ENTS joined into groups: tasks that share a Predicted path end in one group. Each group is in id order; groups are in id order."""
    groups: list[tuple[set[str], list[dict]]] = []  # (paths, members) of every group so far
    for e in ents:
        ps = set(paths_of[e["id"]])
        merged, members = set(ps), [e]
        rest = []
        for gp, gm in groups:
            if gp & ps:
                merged |= gp
                members += gm
            else:
                rest.append((gp, gm))
        groups = [*rest, (merged, members)]
    return sorted((sorted(m, key=_num) for _, m in groups), key=lambda m: _num(m[0]))


def _rebalance(units, cap, min_size) -> list[list[list[dict]]]:
    """Cut UNITS (more than CAP tasks in all) into two chunks in order, both within CAP and at least MIN_SIZE. The cut falls on the unit boundary nearest the middle; when no unit boundary fits, the task list is cut in halves."""
    total = _size(units)
    half = (total + 1) // 2
    best: tuple[int, int] | None = None  # (unit index of the cut, tasks before it)
    before = 0
    for k in range(1, len(units)):
        before += len(units[k - 1])
        if min_size <= before <= cap and min_size <= total - before <= cap and (best is None or abs(before - half) < abs(best[1] - half)):
            best = (k, before)
    if best is not None:
        return [units[: best[0]], units[best[0] :]]
    flat = [e for u in units for e in u]
    return [[flat[:half]], [flat[half:]]]


def _merge_tail(chunks, cap, min_size) -> list[list[list[dict]]]:
    """A last chunk shorter than MIN_SIZE is joined to the one before it when the two fit in CAP; when they do not, the two are rebalanced (see _rebalance) so the last phase meets MIN_SIZE."""
    if len(chunks) > 1 and _size(chunks[-1]) < min_size:
        pair = chunks[-2] + chunks[-1]
        if _size(pair) <= cap:
            chunks[-2:] = [pair]
        else:
            chunks[-2:] = _rebalance(pair, cap, min_size)
    return chunks


def plan_chunks(entries, paths_of, cap, min_size) -> list[list[dict]]:
    """-> the tasks of ENTRIES cut into phases of at most CAP tasks, in order. Tasks are levelled by their depth in the depends graph (no wave is read): a level is kept whole when it fits; a level bigger than CAP is cut by its path groups (a group stays together unless it is bigger than CAP). A task's depends always sit in its phase or an earlier one."""
    depth = depth_of(entries)
    units: list[list[dict]] = []
    for level in sorted({depth[e["id"]] for e in entries}):
        ents = sorted((e for e in entries if depth[e["id"]] == level), key=_num)
        if len(ents) <= cap:
            units.append(ents)
        else:
            units.extend(s for g in _path_groups(ents, paths_of) for s in _split(g, cap))
    return [[e for u in chunk for e in u] for chunk in _merge_tail(_greedy(units, cap), cap, min_size)]


def _drop_early_depends(text, phase_of, index) -> str:
    """TEXT of a task file with the task ids of earlier phases removed from its Depends line (the line goes when no id stays). Other text is kept as it is."""

    def keep(m):
        ids = TASK_ID.findall(m[1])
        kept = [x for x in ids if phase_of.get(x, index) >= index]
        if len(kept) == len(ids):
            return m[0]
        return f"{DEPENDS_PREFIX} {', '.join(kept)}\n" if kept else ""

    return DEPENDS_LINE.sub(keep, text)


def _phase_name(index, chunk) -> str:
    """`NN-tasks-FIRST-LAST`: the phase number and the first and last task number of the chunk."""
    nums = [_num(e) for e in chunk]
    return f"{index + 1:02d}{PHASE_TAG}{min(nums)}-{max(nums)}"


def _move_task(src_dir, dst_dir, e, phase_of, index) -> None:
    """Move the task file of E from SRC_DIR to DST_DIR (os.replace), then drop its Depends ids of earlier phases."""
    dst = os.path.join(dst_dir, f"{e['id']}.md")
    os.replace(os.path.join(src_dir, f"{e['id']}.md"), dst)
    text = read_text(dst)
    kept = _drop_early_depends(text, phase_of, index)
    if kept != text:
        write_text(dst, kept)


def _plan_base(a) -> str:
    """Plan.md text before its `## Phases` table, with the one `none:` checklist line when the plan has no checklist item."""
    base = read_text(plan_path(a)).split(PHASES_HEADING)[0]
    if not base.strip():
        base = f"{PLAN_TITLE}{a.feature}\n\n## Goal\n{NONE_REASON.capitalize()} of {a.feature}.\n\n"
    if not checklist_items(base):
        base = checklist_with(base, [f"- {ACCEPTANCE_NONE_TAG} {NONE_REASON}"])
    return base


def _check_task_files(d, entries) -> None:
    """Raise PlanError when a task of ENTRIES has no task file in the stage folder D."""
    for e in entries:
        if not os.path.isfile(os.path.join(d, f"{e['id']}.md")):
            raise PlanError(f"cannot convert {d}: task file {e['id']}.md is missing")


def _check_targets(d, names) -> None:
    """Raise PlanError before any move when a phase folder NAMES in the stage folder D already exists."""
    taken = [n for n in names if os.path.exists(os.path.join(d, PHASES_DIR, n))]
    if taken:
        raise PlanError(f"cannot convert {d}: phase folder {os.path.join(d, PHASES_DIR, taken[0])} already exists")


def _phase_entry(e, phase_of, index) -> dict:
    """The entry E as the phase INDEX writes it: its depends in this phase or earlier, kept as Depends ids."""
    deps = [x for x in e["depends"] if phase_of.get(x, index) >= index]
    return {**e, "depends": deps, "depends_written": deps}


def _move_chunk(d, name, index, chunk, root_text, phase_of) -> None:
    """Make phase folder NAME (phase INDEX) in D, write its tasks md and task file rows, then move the task files of CHUNK into it."""
    target = os.path.join(d, PHASES_DIR, name)
    os.makedirs(target)
    write_text(tasks_path(target), root_text)
    write_tasks(target, [_phase_entry(e, phase_of, index) for e in chunk])
    for e in chunk:
        _move_task(d, target, e, phase_of, index)


def _phase_row(cfg, d, name, chunk, depends, paths_of) -> dict:
    """The Phases row of phase NAME (its moved tasks are CHUNK): done_when is the project test command, else the first Test line of the last task."""
    last = max(chunk, key=_num)["id"]
    last_text = read_text(os.path.join(d, PHASES_DIR, name, f"{last}.md"))
    return {
        "dir": name,
        "goal": f"tasks {min(chunk, key=_num)['id']} to {last}",
        "done_when": test_command_hint(cfg) or next(iter(test_values(last_text)), ""),
        "depends": depends,
        "paths": list(dict.fromkeys(p for e in chunk for p in paths_of[e["id"]])),
        "status": "todo",
        "tasks": len(chunk),
    }


def convert_stage_to_phases(a) -> list[str] | None:
    """Cut the single stage of feature A (root TASKS.md and task-N.md) into phase folders and write its Plan.md.

    -> the phase folder names in order, or None when the stage has no more than `phase_size` tasks (it stays one stage). Raises PlanError before any move when a task file is missing or a phase folder already exists."""
    d = feature_dir(a)
    if in_phase_dir(d):
        raise PlanError(f"cannot convert {d}: the stage is already inside a phases folder")
    cfg = project(a.dir)
    cap = int(cfg.get("phase_size") or 0)
    if not os.path.exists(tasks_path(d)):
        return None
    entries = entries_to_write(d)
    if not cap or len(entries) <= cap:
        return None
    _check_task_files(d, entries)
    paths_of = {e["id"]: task_paths(d, e["id"]) for e in entries}
    chunks = plan_chunks(entries, paths_of, cap, PHASE_CONVERT_MIN_TASKS)
    names = [_phase_name(i, c) for i, c in enumerate(chunks)]
    _check_targets(d, names)
    phase_of = {e["id"]: i for i, c in enumerate(chunks) for e in c}
    root_text = read_text(tasks_path(d))
    base = _plan_base(a)
    phases = []
    for i, chunk in enumerate(chunks):
        _move_chunk(d, names[i], i, chunk, root_text, phase_of)
        phases.append(_phase_row(cfg, d, names[i], chunk, [names[i - 1]] if i else [], paths_of))
    write_text(plan_path(a), base)
    write_phases(a, phases)
    os.remove(tasks_path(d))
    return names
