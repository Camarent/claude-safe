"""Plan-fix guard: a plan-fix round may rewrite the Done: line of a task file. snapshot() hashes every Done: line before the round, diff() lists the task ids whose Done: changed, settle() restores a Done: line the lead edited since the driver last wrote it and returns the report lines. Never a block."""

import hashlib
import json
import os
import re

from . import plan_files, task_text
from .configuration import PLAN_DONE_STATE_FILE
from .util import read_text, write_text

TASK_FILE_RE = re.compile(r"^(task-\d+)\.md$")  # one task file per task id
DONE_FIELD = "done"  # the TASK_FIELDS key of the Done: line
RESTORED = "plan-fix-restored"  # report prefix: a lead-edited Done: line the round changed, put back
CHANGED = "plan-fix-changed"  # report prefix: a Done: line the round changed, kept


def _digest(text) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _done_texts(d) -> dict:
    """-> {task id: value of its first Done: line} for the task-N.md files of folder D; a task without a Done: line is left out."""
    if not os.path.isdir(d):
        return {}
    out = {}
    for name in sorted(os.listdir(d)):
        m = TASK_FILE_RE.match(name)
        if m and (done := task_text.field(read_text(os.path.join(d, name)), "Done")):
            out[m[1]] = done[0]
    return out


def _hashes(texts) -> dict:
    return {tid: _digest(t) for tid, t in texts.items()}


def _load_state(d) -> dict:
    """-> {task id: Done: hash} the driver last wrote into folder D; {} when none yet or when the state file is corrupt (save_state rewrites it)."""
    try:
        return json.loads(read_text(os.path.join(d, PLAN_DONE_STATE_FILE)) or "{}")
    except ValueError:
        return {}


def snapshot(d) -> dict:
    """-> the Done: lines of folder D before a plan-fix round, and the ids the lead edited since the driver's last state (hash differs; no state yet: none)."""
    texts = _done_texts(d)
    state = _load_state(d)
    lead = sorted(tid for tid, t in texts.items() if tid in state and state[tid] != _digest(t))
    return {"texts": texts, "lead": lead}


def diff(snap, d) -> list[str]:
    """-> the task ids of the snapshot whose Done: line in folder D differs now, sorted."""
    now = _done_texts(d)
    return sorted(tid for tid, t in snap["texts"].items() if tid in now and _digest(now[tid]) != _digest(t))


def _restore(d, tid, text) -> None:
    """Write the Done: value TEXT back into the task file of TID (the one field replaced, the rest kept)."""
    path = os.path.join(d, f"{tid}.md")
    write_text(path, plan_files.set_task_field(read_text(path), tid, DONE_FIELD, text))


def save_state(d) -> None:
    """Record the Done: hashes of folder D as the driver's state: the driver calls it when the plan is written, before any plan-fix round."""
    write_text(os.path.join(d, PLAN_DONE_STATE_FILE), json.dumps(_hashes(_done_texts(d)), sort_keys=True))


def settle(snap, d) -> list[str]:
    """After a plan-fix round: restore each lead-edited Done: line the round changed, save the state, -> the report lines (none when no Done: line changed)."""
    changed = diff(snap, d)
    restored = [tid for tid in changed if tid in snap["lead"]]
    lines = []
    for tid in restored:
        _restore(d, tid, snap["texts"][tid])
        lines.append(f"{RESTORED}: {tid}")
    kept = [tid for tid in changed if tid not in restored]
    if kept:
        lines.append(f"{CHANGED}: {', '.join(kept)}")
    save_state(d)
    return lines
