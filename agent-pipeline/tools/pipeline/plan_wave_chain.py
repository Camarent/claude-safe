"""Wave-chain and orphan-task checks for plan_check. `wave-chain:`: two tasks in different waves share a Predicted path (plan_files.wave_conflict) and the later one reaches the earlier one through no depends chain. `orphan-task:`: a task-N.md file in the stage folder that TASKS.md does not list (a replan dropped the task). Both are errors."""

import os
import re

from .configuration import TASKS_FILE
from .plan_files import task_path_modes, wave_conflict
from .plan_rules_gates import transitive_deps

WAVE_CHAIN_KIND = "wave-chain"
ORPHAN_KIND = "orphan-task"
TASK_FILE_RE = re.compile(r"task-\d+\.md")  # a task file of the stage folder (other names are not task files)


def wave_chain_problems(d, ents) -> list[str]:
    """-> one `wave-chain:` error per pair of tasks in different waves whose Predicted paths conflict while the later task does not depend on the earlier one, directly or through other depends; the line names both ids and the shared path."""
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    out = []
    for early in ents:
        for late in ents:
            if early["wave"] >= late["wave"] or early["id"] in transitive_deps(ents, late["id"]):
                continue
            hit = wave_conflict(modes[early["id"]], modes[late["id"]])
            if hit:
                out.append(
                    f"{WAVE_CHAIN_KIND}: {late['id']} (wave W{late['wave']}) and {early['id']} (wave W{early['wave']}) share {hit[0]}; "
                    f"{late['id']} needs a depends chain to {early['id']}"
                )
    return out


def orphan_problems(d, ents) -> list[str]:
    """-> one `orphan-task:` error naming every task-N.md file of folder D that TASKS.md (ents) does not list; [] when none."""
    if not os.path.isdir(d):
        return []
    listed = {e["id"] for e in ents}
    names = sorted(os.path.splitext(n)[0] for n in os.listdir(d) if TASK_FILE_RE.fullmatch(n))
    orphans = [n for n in names if n not in listed]
    if not orphans:
        return []
    return [f"{ORPHAN_KIND}: {', '.join(orphans)} has a task file but no {TASKS_FILE} entry (a replan may have dropped it)"]
