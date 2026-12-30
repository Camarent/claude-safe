"""Old-form reader: turns a plan's TASKS.md (old wave form or new `Graph: depends` form) and the
merge dispatches of an orch.jsonl into the new form: `depends` per task, batch keys per merge step.

It stays, with the aliases `--max-waves` and `--close-wave`, as long as a stage without a finished retro has wave ids (`merge-w<N>`) in its orch.jsonl: such a
stage could not resume without them, and the fixer closes its red merge with `--close-wave`. Remove all three together once no project holds such a stage."""

import itertools
import os
import re
from dataclasses import dataclass

from .configuration import BATCH_KEY_PREFIX, EV_DISPATCH, EV_SKIP, MERGE_BATCH_STEP_PREFIX, MERGE_STEP_PREFIX
from .tasks import add_depends, parse_tasks, row_lines, task_row
from .util import read_text

TASK_FILE_EXT = ".md"  # the suffix of a task file: <task_dir>/<id>.md
NEW_FORM_LINE = re.compile(r"^\s*Graph\s*:\s*depends\s*$", re.I | re.M)  # the header line that marks a plan in the new form
_MERGE_STEP = re.compile(
    rf"{re.escape(MERGE_STEP_PREFIX)}(\d+)(?:-(late|p)(\d*))?"
)  # <prefix><N> (base), <prefix><N>-late[k], <prefix><N>-p[k]; other ladder ids do not match
BATCH_STEP = re.compile(rf"{re.escape(MERGE_BATCH_STEP_PREFIX)}(\d+)")  # the base step of a batch: merge-b<k>; its ladder ids do not match


@dataclass(frozen=True, slots=True)
class BatchLadder:
    """One late merge batch: its key b<k>, the event index of its base dispatch and the task ids it covers (fixed at dispatch)."""

    key: str
    index: int
    members: tuple[str, ...]


def batch_ladders(evs: list[dict]) -> list[BatchLadder]:
    """-> one BatchLadder per base dispatch merge-b<k> in the log, oldest first. A dispatch without a `tasks` list covers no task."""
    out: list[BatchLadder] = []
    for i, e in enumerate(evs):
        m = BATCH_STEP.fullmatch(str(e.get("task", ""))) if e["ev"] == EV_DISPATCH else None
        if m:
            out.append(BatchLadder(f"{BATCH_KEY_PREFIX}{m[1]}", i, tuple(e.get("tasks", []))))
    return out


@dataclass(frozen=True, slots=True)
class MergeBatch:
    """One merge batch key of a wave: `w<N>` for the base merge, `w<N>-late<k>` or `w<N>-p<k>` for the later ones."""

    key: str
    wave: int
    step: str
    members: tuple[str, ...]
    closed: bool


def is_new_form(tasks_text: str) -> bool:
    """True when the TASKS.md text has the header line `Graph: depends`."""
    return NEW_FORM_LINE.search(tasks_text) is not None


def add_task_file_depends(row: dict, task_dir: str) -> None:
    """Adds the ids of the `Depends:` lines of the task file <task_dir>/<id>.md to ROW's depends, no duplicates. No task file, no change."""
    tf = os.path.join(task_dir, row["id"] + TASK_FILE_EXT)
    if os.path.exists(tf):
        for line in read_text(tf).splitlines():
            add_depends(row, line)


def _new_form_tasks(tasks_text: str, task_dir: str) -> list[dict]:
    """-> the tasks of a new-form TASKS.md: id and depends from the task rows, their Depends lines and the Depends lines of
    their task files in TASK_DIR; no wave is read or derived."""
    rows: list[dict] = []
    cur = None
    for line in row_lines(tasks_text):
        row = task_row(line)
        if row:
            row.setdefault("depends", [])
            rows.append(row)
            cur = row
        if cur:
            add_depends(cur, line)
    for row in rows:
        add_task_file_depends(row, task_dir)
    return rows


def read_tasks(tasks_md) -> list[dict]:
    """-> the plan's tasks. New form: `depends` from the Depends lines (TASKS.md and task files), no wave.
    Old form: the parse_tasks output, unchanged (its waves and explicit depends only)."""
    if not os.path.exists(tasks_md):
        return []  # brief-only stage: the architect writes TASKS.md later
    text = read_text(tasks_md)
    if is_new_form(text):
        return _new_form_tasks(text, os.path.dirname(tasks_md))
    return parse_tasks(tasks_md)


def effective_depends(tasks: list[dict]) -> dict[str, tuple[str, ...]]:
    """-> {task id: ids it waits for} of an old-form task list.
    Explicit Depends lines are used when the plan has any (C2); a plan with none: each task waits
    for every task of the wave before its own (C3). Every task of a later wave also waits for each
    manual step of an earlier wave (C4)."""
    waves = sorted({t["wave"] for t in tasks})
    before = {later: [t["id"] for t in tasks if t["wave"] == earlier] for earlier, later in itertools.pairwise(waves)}
    plan_has_depends = any("depends" in t for t in tasks)
    manual = [t for t in tasks if t.get("manual")]
    out: dict[str, tuple[str, ...]] = {}
    for t in tasks:
        ids = list(t.get("depends", [])) if plan_has_depends else list(before.get(t["wave"], []))
        ids += [m["id"] for m in manual if m["wave"] < t["wave"] and m["id"] not in ids]
        out[t["id"]] = tuple(ids)
    return out


def merge_batches(evs: list[dict], tasks: list[dict]) -> list[MergeBatch]:
    """-> one MergeBatch per batch key in the log, first dispatch first.
    Members: the dispatch's `tasks` field, else the tasks of its wave. A skip of `merge-w<N>` closes every batch of wave N."""
    skipped = {int(m[1]) for e in evs if e["ev"] == EV_SKIP for m in [_MERGE_STEP.fullmatch(str(e.get("task", "")))] if m and m[2] is None}
    found: dict[str, MergeBatch] = {}
    for e in evs:
        m = _MERGE_STEP.fullmatch(str(e.get("task", ""))) if e["ev"] == EV_DISPATCH else None
        if not m:
            continue
        wave = int(m[1])
        key = f"w{wave}" if m[2] is None else f"w{wave}-{m[2]}{int(m[3] or 1)}"
        members = e["tasks"] if "tasks" in e else [t["id"] for t in tasks if t.get("wave") == wave]
        found[key] = MergeBatch(key, wave, e["task"], tuple(members), wave in skipped)
    return list(found.values())
