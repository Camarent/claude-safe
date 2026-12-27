"""cs-plan rewave: move a late task (plan_late_wave) to its earliest wave, rewriting the TASKS.md Plan list and Graph and the `Wave:` line of its task file. A move that a Predicted-path conflict or a depends order forbids is refused."""

import os
import re

from .plan_files import read_entries, read_text, task_path_modes, wave_conflict, write_tasks, write_text, written_depends
from .plan_late_wave import earliest_waves
from .plan_phases import PlanError

WAVE_LINE = re.compile(r"(?m)^Wave: W\d+")


def _refusal(e, target, ents, modes) -> str | None:
    """-> why task E cannot move to wave TARGET, None when it can."""
    wave_of = {x["id"]: x["wave"] for x in ents}
    for x in ents:
        if x["id"] != e["id"] and x["wave"] == target and wave_conflict(modes[e["id"]], modes[x["id"]]):
            return f"shares Predicted paths with {x['id']} in wave {target}"
    for dep in written_depends(e):
        if dep in wave_of and wave_of[dep] >= target:
            return f"goes ahead of its depends target {dep} in wave {wave_of[dep]}"
    return None


def _wave_line_rewrite(d, tid, wave) -> str:
    """-> content of TID's task file with its `Wave:` line set to WAVE; PlanError when the file has no Wave line."""
    text, n = WAVE_LINE.subn(f"Wave: W{wave}", read_text(os.path.join(d, f"{tid}.md")), count=1)
    if n == 0:
        raise PlanError(f"rewave: {tid}.md has no 'Wave: W<n>' line to rewrite")
    return text


def set_wave(d, tid, wave) -> None:
    """Move TID to WAVE (edit-task --wave); a PlanError, nothing written, when the move shares a Predicted path with a task of WAVE or goes ahead of a depends target."""
    ents = read_entries(d)
    e = next(x for x in ents if x["id"] == tid)
    modes = {x["id"]: task_path_modes(d, x["id"]) for x in ents}
    why = _refusal(e, wave, ents, modes)
    if why:
        raise PlanError(f"rewave: cannot move {tid} to wave {wave}: it {why}")
    text = _wave_line_rewrite(d, tid, wave)
    e["wave"] = wave
    write_tasks(d, ents)
    write_text(os.path.join(d, f"{tid}.md"), text)


def rewave(d, task_id=None) -> list[tuple[str, int, int]]:
    """-> [(task id, old wave, new wave)] for each late task moved (only TASK_ID when given); [] when none is late, and then nothing is written. A PlanError, nothing written, when a move shares a Predicted path with a task of its target wave or goes ahead of a depends target."""
    ents = read_entries(d)
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    moves = []
    for e in sorted(ents, key=lambda x: x["wave"]):
        if task_id is not None and e["id"] != task_id:
            continue
        target = earliest_waves(d, ents)[e["id"]]
        if e["wave"] <= target:
            continue
        why = _refusal(e, target, ents, modes)
        if why:
            raise PlanError(f"rewave: cannot move {e['id']} to wave {target}: it {why}")
        moves.append((e["id"], e["wave"], target))
        e["wave"] = target
    if moves:
        rewritten = [(tid, _wave_line_rewrite(d, tid, new)) for tid, _, new in moves]
        write_tasks(d, ents)
        for tid, text in rewritten:
            write_text(os.path.join(d, f"{tid}.md"), text)
    return moves
