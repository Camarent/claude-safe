"""Gate artifacts: keep the files a red task gate run left in its job worktree (screenshots, page dumps, logs) in a run folder below the stage work folder, so the fixer and the BLOCKED tail can name them.

A file is kept when a `gate_artifact_globs` pattern matches it below the worktree and it was modified since the gate run started. Symlinks and matches that resolve outside the worktree are never copied. The caps GATE_ARTIFACT_MAX_FILES and GATE_ARTIFACT_MAX_BYTES bound one run folder. A copy error is logged and skipped: it never changes a gate verdict. Per task only the newest GATE_ARTIFACT_KEEP_KEY run folders are kept; the older ones are removed, never a link."""

import fnmatch
import glob
import os
import shutil
import tempfile

from pipeline.configuration import (
    GATE_ARTIFACT_DIR,
    GATE_ARTIFACT_GLOBS_DEFAULT,
    GATE_ARTIFACT_GLOBS_KEY,
    GATE_ARTIFACT_KEEP_DEFAULT,
    GATE_ARTIFACT_KEEP_KEY,
    GATE_ARTIFACT_MAX_BYTES,
    GATE_ARTIFACT_MAX_FILES,
    GATE_ARTIFACT_MAX_VISITED,
    GATE_ARTIFACT_MTIME_SLACK_S,
    WORK_DIR,
)
from pipeline.util import swallowed


def _inside(path, root):
    """True when PATH, with links resolved, is ROOT or below it."""
    real = os.path.realpath(path)
    return real == root or real.startswith(root + os.sep)


def _walk_files(worktree, pattern):
    """-> the files below the literal folder part of PATTERN, from a walk that never enters a linked folder. A pattern without glob magic names one file and yields it. A folder listing that takes the walk past GATE_ARTIFACT_MAX_VISITED entries ends it with a swallowed note."""
    literal = []
    for part in pattern.split("/"):
        if glob.has_magic(part):
            break
        literal.append(part)
    start = os.path.join(worktree, *literal)
    if os.path.islink(start):
        return
    if os.path.isfile(start):
        yield start
        return
    seen = 0
    for dirpath, dirnames, filenames in os.walk(start):
        seen += len(dirnames) + len(filenames)
        if seen > GATE_ARTIFACT_MAX_VISITED:
            swallowed("gate_artifacts._walk_files", OSError(f"visited bound {GATE_ARTIFACT_MAX_VISITED} passed at {seen} entries below {start}"))
            return
        for name in filenames:
            yield os.path.join(dirpath, name)


def _glob_match(pattern_parts, path_parts):
    """True when the glob segments PATTERN_PARTS match the path segments PATH_PARTS; a `**` segment matches any number of segments, `*` and `?` stay within one segment. Like glob, a segment starting with "." matches only a pattern segment that starts with "."."""
    if not pattern_parts:
        return not path_parts
    head, rest = pattern_parts[0], pattern_parts[1:]
    if head == "**":
        span = 0
        while span < len(path_parts) and not path_parts[span].startswith("."):
            span += 1  # `**` never spans a dot-segment
        return any(_glob_match(rest, path_parts[i:]) for i in range(span + 1))
    if path_parts and path_parts[0].startswith(".") and not head.startswith("."):
        return False  # glob's hidden-name rule
    return bool(path_parts) and fnmatch.fnmatchcase(path_parts[0], head) and _glob_match(rest, path_parts[1:])


def _matches(worktree, globs, started):
    """-> (path, size) for each file below WORKTREE that a GLOBS pattern matches and that was modified at or after STARTED, sorted by path. Symlinks and files resolving outside the worktree are left out, and so is a file that vanishes before its lookup."""
    root = os.path.realpath(worktree)
    found = {}
    for pattern in globs:
        parts = pattern.split("/")
        for p in _walk_files(worktree, pattern):
            if p in found or not _glob_match(parts, os.path.relpath(p, worktree).split(os.sep)) or os.path.islink(p) or not _inside(p, root):
                continue
            try:
                st = os.stat(p)
            except OSError as ex:
                swallowed("gate_artifacts._matches", ex)
                continue
            if st.st_mtime >= started - GATE_ARTIFACT_MTIME_SLACK_S:
                found[p] = st.st_size
    return sorted(found.items())


def _task_run_folders(parent, task):
    """-> (mtime, path) of each run folder of TASK in PARENT: a real folder (no link) named `<task>-<suffix>`, the suffix with no dash."""
    prefix = f"{task}-"
    with os.scandir(parent) as entries:
        return [
            (entry.stat(follow_symlinks=False).st_mtime, entry.path)
            for entry in entries
            if entry.name.startswith(prefix) and "-" not in entry.name[len(prefix) :] and entry.is_dir(follow_symlinks=False)
        ]


def _prune(parent, task, keep):
    """Remove the run folders of TASK in PARENT older than the KEEP newest. Links are never followed or removed; a folder that cannot be removed is a swallowed note."""
    try:
        runs = [path for _, path in sorted(_task_run_folders(parent, task), reverse=True)]
    except OSError as ex:
        swallowed("gate_artifacts._prune", ex)
        return
    for path in runs[keep:]:
        try:
            shutil.rmtree(path)
        except OSError as ex:
            swallowed("gate_artifacts._prune", ex)


def _keep_count(value):
    """-> the run folders of a task to keep for the project setting VALUE: an int (a bool is not one) below 1 reads as 1; any other value reads as GATE_ARTIFACT_KEEP_DEFAULT."""
    if isinstance(value, bool) or not isinstance(value, int):
        return GATE_ARTIFACT_KEEP_DEFAULT
    return max(1, value)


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
    for p, size in files:
        if copied >= GATE_ARTIFACT_MAX_FILES:
            break
        if total + size > GATE_ARTIFACT_MAX_BYTES:
            continue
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
    # the run just written is the newest, so it always stays
    _prune(parent, task, _keep_count(cfg.get(GATE_ARTIFACT_KEEP_KEY, GATE_ARTIFACT_KEEP_DEFAULT)))
    return dest
