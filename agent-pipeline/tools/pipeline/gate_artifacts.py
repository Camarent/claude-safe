"""Gate artifacts: keep the files a red task gate run left in its job worktree (screenshots, page dumps, logs) in a run folder below the stage work folder, so the fixer and the BLOCKED tail can name them.

A file is kept when a `gate_artifact_globs` pattern matches it below the worktree and it was modified since the gate run started. Symlinks and matches that resolve outside the worktree are never copied. The caps GATE_ARTIFACT_MAX_FILES and GATE_ARTIFACT_MAX_BYTES bound one run folder. A copy error is logged and skipped: it never changes a gate verdict."""

import glob
import os
import shutil
import tempfile

from pipeline.configuration import (
    GATE_ARTIFACT_DIR,
    GATE_ARTIFACT_GLOBS_DEFAULT,
    GATE_ARTIFACT_GLOBS_KEY,
    GATE_ARTIFACT_MAX_BYTES,
    GATE_ARTIFACT_MAX_FILES,
    WORK_DIR,
)
from pipeline.util import swallowed


def _inside(path, root):
    """True when PATH, with links resolved, is ROOT or below it."""
    real = os.path.realpath(path)
    return real == root or real.startswith(root + os.sep)


def _matches(worktree, globs, started):
    """-> the files below WORKTREE that a GLOBS pattern matches and that were modified at or after STARTED, sorted. Symlinks and files resolving outside the worktree are left out."""
    root = os.path.realpath(worktree)
    found = set()
    for pattern in globs:
        for p in glob.glob(os.path.join(worktree, pattern), recursive=True):
            if os.path.isfile(p) and not os.path.islink(p) and _inside(p, root) and os.path.getmtime(p) >= started:
                found.add(p)
    return sorted(found)


def collect(worktree, project_dir, stage, task, started, cfg):
    """-> the absolute run folder holding the copies of the artifacts of a gate run in WORKTREE, or "" when nothing matched or nothing could be copied.
    The run folder is new, below PROJECT_DIR/WORK_DIR/STAGE/GATE_ARTIFACT_DIR, and keeps the relative paths of the files. STARTED is the time (epoch seconds) the gate run began; CFG is the project settings."""
    globs = cfg.get(GATE_ARTIFACT_GLOBS_KEY, GATE_ARTIFACT_GLOBS_DEFAULT)
    files = _matches(worktree, globs, started)
    if not files:
        return ""
    try:
        parent = os.path.join(os.path.abspath(project_dir), WORK_DIR, stage, GATE_ARTIFACT_DIR)
        os.makedirs(parent, exist_ok=True)
        dest = tempfile.mkdtemp(prefix=f"{task}-", dir=parent)
    except OSError as ex:
        swallowed("gate_artifacts.collect", ex)
        return ""
    copied, total = 0, 0
    for p in files:
        size = os.path.getsize(p)
        if copied >= GATE_ARTIFACT_MAX_FILES or total + size > GATE_ARTIFACT_MAX_BYTES:
            break
        out = os.path.join(dest, os.path.relpath(p, worktree))
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(p, out)
        except OSError as ex:
            swallowed("gate_artifacts.collect", ex)
            continue
        copied += 1
        total += size
    if not copied:
        shutil.rmtree(dest, ignore_errors=True)
        return ""
    return dest
