"""The task trees of a merge: a red merge gate command is run again in the job worktree of each merged task, so its record says whether the
task's own tree was red too. Each tree is left as it was: a tree with changes is not run in at all, and what a run wrote is undone after it."""

import os
import re
import shutil
import tempfile

from . import gitx, worktree_base

# Bounds of the snapshot of a task's ignored files (target/, node_modules, venv): a tree above either cap is not run.
SNAPSHOT_MAX_BYTES = 512 * 1024 * 1024
SNAPSHOT_MAX_FILES = 10_000

# Parts of a failure text that differ between two runs of the same failure: lines with a pid or a timeout, and tokens that are
# a timing, an absolute (temp or checkout) path or a pid.
_VOLATILE_LINE = re.compile(r"\bpids?\b|\btimed out\b", re.IGNORECASE)
_VOLATILE_TOKEN = re.compile(r"(?<![\w/])/\S*|\b\d+(?:\.\d+)?(?:ms|us|s)\b|\bpid\s*\d+", re.IGNORECASE)
# The qrun summary of a red command (`FAIL exit N (log: <path>)`): it names the exit code and the log, not the failure.
_QRUN_SUMMARY = re.compile(r"^\s*FAIL exit \d+ \(log: ")


def failure_signature(text: str) -> str:
    """The failure TEXT as a string that compares equal for the same failure run in two trees: volatile lines, the qrun summary line and
    the timings, pids and absolute paths of the rest are removed. Empty when nothing is left, e.g. a silent failure: no failure text."""
    kept = (_VOLATILE_TOKEN.sub("", line).strip() for line in text.splitlines() if not _VOLATILE_LINE.search(line) and not _QRUN_SUMMARY.match(line))
    return "\n".join(line for line in kept if line)


def _job_root(a_dir, stage, task) -> str | None:
    """The job worktree of TASK (its repo root), None when the task has none."""
    _cfg, _repo, root, _branch = worktree_base.layout(a_dir, stage, task)
    return root if os.path.exists(os.path.join(root, ".git")) else None


def _clean(root) -> bool:
    """True when the worktree ROOT has no changes (ignored files do not count); a git error counts as not clean."""
    return gitx.try_out(root, "status", "--porcelain") == ""


def _ignored(root) -> set[str] | None:
    """The ignored files under ROOT as repo-relative paths; None when git fails. -z keeps each name exact (no quoting, no newline split)."""
    out = gitx.try_out(root, "ls-files", "-o", "-i", "--exclude-standard", "-z")
    return None if out is None else {rel for rel in out.split("\0") if rel}


def _remove_new(root, rel) -> None:
    """Remove the file REL under ROOT, then each directory above it that the removal left empty (never ROOT itself)."""
    path = os.path.join(root, rel)
    os.remove(path)
    parent = os.path.dirname(path)
    while os.path.abspath(parent) != os.path.abspath(root):
        try:
            os.rmdir(parent)
        except OSError:  # not empty: the directory stays
            break
        parent = os.path.dirname(parent)


def _snapshot(root, before: set[str], store: str) -> dict[str, tuple[int, int]] | None:
    """Copy each ignored file of BEFORE under ROOT to STORE -> {rel: (size, mtime_ns)} of the source, so _restore can put the old bytes
    back when a run overwrote or removed the file. A file that cannot be read is not copied, so a run that changes it is not undone
    (a write-only file, mode 0200, is one such case). None when the files exceed
    SNAPSHOT_MAX_FILES or SNAPSHOT_MAX_BYTES: nothing is copied past the cap, and the caller runs nothing."""
    stats: dict[str, tuple[int, int]] = {}
    total = 0
    for rel in sorted(before):
        src = os.path.join(root, rel)
        if os.path.islink(src) or not os.path.isfile(src):
            continue
        try:
            st = os.stat(src)
        except OSError:  # unreadable: no snapshot, so no restore for this file
            continue
        if len(stats) >= SNAPSHOT_MAX_FILES or total + st.st_size > SNAPSHOT_MAX_BYTES:
            return None
        dst = os.path.join(store, rel)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        except OSError:  # unreadable (mode 000): no snapshot, so no restore for this file
            continue
        stats[rel] = (st.st_size, st.st_mtime_ns)
        total += st.st_size
    return stats


def _restore(root, before: set[str], store: str, stats: dict[str, tuple[int, int]]) -> None:
    """Undo what a run wrote in ROOT: its changes to tracked files, its untracked files (the tree was clean before the run), its new
    ignored files, and the old bytes of the pre-existing ignored files of BEFORE that the run changed (snapshotted in STORE)."""
    gitx.try_run(root, "checkout", "--", ".")
    gitx.try_run(root, "clean", "-fdq")
    for rel in sorted((_ignored(root) or set()) - before):
        _remove_new(root, rel)
    errors: list[OSError] = []
    for rel, (size, mtime) in sorted(stats.items()):
        path = os.path.join(root, rel)
        try:
            st = os.stat(path)
            if (st.st_size, st.st_mtime_ns) == (size, mtime):
                continue  # the run did not touch the file
        except OSError:  # the run removed it
            pass
        try:
            if os.path.isdir(path):  # copy2 would copy into it: the old file is not put back, so report it
                raise IsADirectoryError(f"a directory sits where the ignored file {rel} was: not restored")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copy2(os.path.join(store, rel), path)
        except OSError as err:  # e.g. a directory now sits where the file was: keep restoring the rest
            errors.append(err)
    if errors:  # raised after the loop, so the caller sees the failure with every other file restored
        raise errors[0]


def _run_undone(root, cmds, run_in, before: set[str], store: str):
    """-> the results of RUN_IN in ROOT, undone afterwards; None when the snapshot is over the cap (nothing ran)."""
    stats = _snapshot(root, before, store)
    if stats is None:
        return None
    try:
        return run_in(root, cmds)
    finally:
        _restore(root, before, store, stats)


def red_on_tasks(a_dir, stage, tasks, cmds, run_in, bad_rcs) -> dict[str, tuple[bool, str]]:
    """-> {cmd: (red, text)}: red is True when a checked task tree is red on it, False when every checked tree is green; text is the failure
    text of every red run of cmd, one after the other ("" when green). A command gets no key when no tree was
    checked or every run was in BAD_RCS (a timeout or a command that cannot run). RUN_IN(root, cmds) -> [(cmd, rc, secs, text)] runs CMDS in ROOT.
    A task with no job worktree, a worktree with changes, a worktree whose ignored files cannot be listed, or one whose ignored files are over
    the snapshot cap, is skipped. The old bytes of the pre-existing ignored files are snapshotted before the run and put back after it. A task
    whose run, snapshot or restore raises OSError is skipped too: the merge verdict stands without it."""
    if not cmds:
        return {}
    verdict: dict[str, tuple[bool, str]] = {}
    for task in tasks:
        root = _job_root(a_dir, stage, task)
        if root is None or not _clean(root):
            continue
        before = _ignored(root)
        if before is None:  # cannot list the ignored files: a run here could not be undone
            continue
        store = tempfile.mkdtemp(prefix="task-tree-")
        try:
            results = _run_undone(root, cmds, run_in, before, store)
        except OSError:  # this tree could not be run or undone: its commands stay unchecked
            continue
        finally:
            shutil.rmtree(store, ignore_errors=True)
        if results is None:  # over the snapshot cap: not run
            continue
        for cmd, rc, _secs, text in results:
            if rc in bad_rcs:
                continue
            red, kept = verdict.get(cmd, (False, ""))
            verdict[cmd] = (red or bool(rc), "\n".join(filter(None, (kept, text))) if rc else kept)
    return verdict
