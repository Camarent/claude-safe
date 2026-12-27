"""Undo a dev's exec-bit flip in its job worktrees before the Test lines and the review run. Split from worktree_merge.py, which is at its line limit."""

import os
import pathlib

from . import worktree_base, worktree_marks, worktree_merge
from .configuration import MODE_CHANGE_TO_EXEC, WORK_DIR, work_branch
from .preflight import mode_lines


def _predicted_shebang(w, local, predicted, rel) -> bool:
    """True when job file LOCAL of worktree W is a predicted path whose first bytes are `#!`: a script the task may keep executable."""
    if not worktree_merge.predicted_match(local, predicted, rel):
        return False
    with open(os.path.join(w, local), "rb") as fh:
        return fh.read(2) == b"#!"


def repair_mode_changes(a_dir, stage, task) -> list[str]:
    """Undo an exec-bit flip the dev made: each file that the job change turns from 100644 to 100755 (`git diff --summary` against the stage branch, per job worktree) loses the exec bit on disk and in the index. Kept as the dev made it: a path with a brief Mode line, and a predicted file with a shebang. -> the repaired workspace-relative paths."""
    cfg, _branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    want = work_branch(cfg, stage)
    predicted = worktree_merge.task_predicted(a_dir, stage, task)
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    kept = {m for m, _ in mode_lines(brief.read_text(encoding="utf-8", errors="replace"))} if brief.is_file() else set()
    fixed = []
    for rel, r, w in parts:
        for line in worktree_base.git(w, "diff", "--summary", worktree_base.base_branch(r, want)).split("\n"):
            if MODE_CHANGE_TO_EXEC not in line:
                continue
            local = line.split(MODE_CHANGE_TO_EXEC, 1)[1].strip()
            ws = f"{rel}/{local}" if rel else local
            disk = os.path.join(w, local)
            if not os.path.isfile(disk):  # removed or a dangling symlink since the diff: nothing to chmod
                continue
            if ws in kept or _predicted_shebang(w, local, predicted, rel):
                continue
            os.chmod(disk, os.stat(disk).st_mode & ~0o111)  # the add stages the disk mode, so the disk bit goes too
            worktree_base.git(w, "update-index", "--chmod=-x", "--", local)
            fixed.append(ws)
    return fixed
