"""Whether a red merge gate command was already red on the tree of a merged task, before the merge. Only a red merge asks."""

import os
import subprocess
from collections.abc import Callable, Collection, Iterable, Sequence

from . import gate_record, gitx, worktree_base, worktree_marks

Part = tuple[str, str, str]  # (path in the repo, main repo, job worktree), as worktree_marks.task_parts gives them
RunIn = Callable[[str, list[str]], Iterable[tuple[str, int]]]  # (folder, commands) -> (command, exit code) of each


def _undo(parts: Sequence[Part]) -> None:
    """Put the tracked files back and remove the untracked ones a run left in the worktrees PARTS, which were clean before it: a worktree with changes
    is not removed after the merge. Ignored files stay as the run left them, the removal takes them too."""
    nested = [rel for rel, _repo, _w in parts if rel]
    kept = [f"--exclude=/{name}" for name in (*worktree_base.LINK, *nested)]  # the links and nested worktrees the pipeline made
    for _rel, _repo, w in parts:
        gitx.try_run(w, "reset", "--hard", "-q")
        gitx.try_run(w, "clean", "-ffdq", *kept)


def _answers(a_dir, stage, task, cmds: list[str], run_in: RunIn, env) -> dict[str, int]:
    """-> {command: exit code} on the tree of TASK: from the record of its task gate on this same tree, else from a run in its job worktree. Empty when
    the worktree is gone or has changes."""
    _cfg, _branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    root = next((w for rel, _repo, w in parts if not rel and os.path.exists(os.path.join(w, ".git"))), "")
    if not root or any(worktree_marks.dirty_tree(w, repo, skip_link=True) for _rel, repo, w in parts):
        return {}
    known = gate_record.task_gate_rcs(root, cmds, env)
    left = [c for c in cmds if c not in known]
    if left:
        try:
            known.update(run_in(root, left))
        finally:
            _undo(parts)
    return known


def red_on_tasks(a_dir, stage, tasks: Iterable[str], cmds: Sequence[str], run_in: RunIn, no_answer: Collection[int], env=None) -> dict[str, bool]:
    """-> {command: True when it is red on the tree of one of TASKS, False when it is green on all of them} for the commands CMDS, by the exit code alone.
    A command that is red on no tree and has no answer from one of them gets no key; an exit code in NO_ANSWER (a timeout, a command that cannot run) is
    none. No command runs on another tree once it is red on one. RUN_IN runs commands in a folder; ENV is the project's test_env setting, which the gate
    records go by. Never raises for a tree that cannot be read: the verdict of the merge stands without it."""
    found: dict[str, bool] = {}
    for n, task in enumerate(tasks):
        left = [c for c in cmds if not found.get(c)]
        try:
            rcs = _answers(a_dir, stage, task, left, run_in, env) if left else {}
        except (OSError, RuntimeError, subprocess.SubprocessError):
            rcs = {}
        for c in left:
            if rcs.get(c, 0) and rcs[c] not in no_answer:
                found[c] = True
            elif rcs.get(c) == 0 and (n == 0 or c in found):  # green so far on every tree
                found[c] = False
            else:
                found.pop(c, None)
    return found
