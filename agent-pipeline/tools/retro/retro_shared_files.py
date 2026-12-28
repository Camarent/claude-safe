"""Retro section: the files most shared between tasks and the longest dependency chain each one forced (script, no model).

A file is shared when two or more tasks predict it in their Predicted paths. Its count is the number of those tasks, summed over
the phases of the folder. Its chain is the most of those tasks that wait for each other in a row, directly or through other tasks
of the same phase (the chain is taken per phase, then the largest). A folder with a phases folder reads each phase's TASKS.md;
any other folder reads its own TASKS.md. Input: TASKS.md and the task files only.
"""

import collections
import os

from pipeline.configuration import PHASES_DIR, RETRO_SHARED_FILES_TOP, TASKS_FILE
from pipeline.plan_files import task_path_modes
from pipeline.plan_wave_chain import depends_closure
from pipeline.tasks import parse_tasks

SHARED_MIN = 2  # a file is in the section when this many tasks predict it


def phase_folders(folder):
    """-> the phase folders of FOLDER (sorted), or [FOLDER] itself when it has no phases folder."""
    root = os.path.join(folder, PHASES_DIR)
    if not os.path.isdir(root):
        return [folder]
    return [os.path.join(root, d) for d in sorted(os.listdir(root)) if os.path.isdir(os.path.join(root, d))]


def _chain(ids, closure):
    """-> the most of IDS that wait for each other in a row (each waits for the one before, directly or through other tasks)."""
    length: dict = {}

    def run(t):
        if t not in length:
            length[t] = 1  # set before the recursion: a dependency cycle ends here instead of looping
            length[t] = 1 + max((run(u) for u in ids if u != t and u in closure[t]), default=0)
        return length[t]

    return max(run(t) for t in ids)


def _phase_users(phase):
    """-> ({file: [task ids that predict it]}, depends closure) of one phase's TASKS.md."""
    ents = parse_tasks(os.path.join(phase, TASKS_FILE))
    closure = depends_closure(ents)
    users: dict = collections.defaultdict(list)
    for e in ents:
        for f in dict.fromkeys(f for f, _ in task_path_modes(phase, e["id"])):
            users[f].append(e["id"])
    return users, closure


def shared_rows(folder):
    """-> [(file, count, chain)] for the files two or more tasks predict, most shared first (count, then chain, then path)."""
    count: collections.Counter = collections.Counter()
    chain: dict = {}
    for phase in phase_folders(folder):
        users, closure = _phase_users(phase)
        for f, ids in users.items():
            count[f] += len(ids)
            chain[f] = max(chain.get(f, 0), _chain(ids, closure))
    shared = [(f, n, chain[f]) for f, n in count.items() if n >= SHARED_MIN]
    return sorted(shared, key=lambda r: (-r[1], -r[2], r[0]))


def shared_lines(folder):
    """-> the `Files shared between tasks` section lines for FOLDER; a single line when no file is in two tasks."""
    head = f"## Files shared between tasks (script, top {RETRO_SHARED_FILES_TOP} by task count, then chain)"
    rows = shared_rows(folder)
    if not rows:
        return ["", head, "- no file is in two tasks"]
    return ["", head] + [f"- {f}: {n} tasks, chain {c}" for f, n, c in rows[:RETRO_SHARED_FILES_TOP]]
