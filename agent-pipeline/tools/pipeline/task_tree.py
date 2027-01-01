"""The task trees of a merge: a red merge gate command is run again in the job worktree of each merged task, so its record says whether the
task's own tree was red too. Each tree is left as it was: a tree with changes is not run in at all, and what a run wrote is undone after it."""

import os
import shutil
import tempfile

from . import gitx, worktree_base


def _job_root(a_dir, stage, task) -> str | None:
    """The job worktree of TASK (its repo root), None when the task has none."""
    _cfg, _repo, root, _branch = worktree_base.layout(a_dir, stage, task)
    return root if os.path.exists(os.path.join(root, ".git")) else None


def _clean(root) -> bool:
    """True when the worktree ROOT has no changes (ignored files do not count); a git error counts as not clean."""
    return gitx.try_out(root, "status", "--porcelain") == ""


def _ignored(root) -> set[str] | None:
    """The ignored files under ROOT as repo-relative paths; None when git fails."""
    out = gitx.try_out(root, "ls-files", "-o", "-i", "--exclude-standard")
    return None if out is None else set(out.splitlines())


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


def _snapshot(root, before: set[str], store: str) -> dict[str, tuple[int, int]]:
    """Copy each ignored file of BEFORE under ROOT to STORE -> {rel: (size, mtime_ns)} of the source, so _restore can put the old bytes
    back when a run overwrote or removed the file."""
    stats: dict[str, tuple[int, int]] = {}
    for rel in sorted(before):
        src = os.path.join(root, rel)
        if os.path.islink(src) or not os.path.isfile(src):
            continue
        st = os.stat(src)
        stats[rel] = (st.st_size, st.st_mtime_ns)
        dst = os.path.join(store, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    return stats


def _restore(root, before: set[str], store: str, stats: dict[str, tuple[int, int]]) -> None:
    """Undo what a run wrote in ROOT: its changes to tracked files, its untracked files (the tree was clean before the run), its new
    ignored files, and the old bytes of the pre-existing ignored files of BEFORE that the run changed (snapshotted in STORE)."""
    gitx.try_run(root, "checkout", "--", ".")
    gitx.try_run(root, "clean", "-fdq")
    for rel in sorted((_ignored(root) or set()) - before):
        _remove_new(root, rel)
    for rel, (size, mtime) in sorted(stats.items()):
        path = os.path.join(root, rel)
        try:
            st = os.stat(path)
            if (st.st_size, st.st_mtime_ns) == (size, mtime):
                continue  # the run did not touch the file
        except OSError:  # the run removed it
            pass
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy2(os.path.join(store, rel), path)


def red_on_tasks(a_dir, stage, tasks, cmds, run_in, bad_rcs) -> dict[str, bool]:
    """-> {cmd: True when a checked task tree is red on it, False when every checked tree is green}. A command gets no key when no tree was
    checked or every run was in BAD_RCS (a timeout or a command that cannot run). RUN_IN(root, cmds) -> [(cmd, rc, secs, text)] runs CMDS in ROOT.
    A task with no job worktree, a worktree with changes, or a worktree whose ignored files cannot be listed, is skipped. The old bytes of the
    pre-existing ignored files are snapshotted before the run and put back after it."""
    if not cmds:
        return {}
    verdict: dict[str, bool] = {}
    for task in tasks:
        root = _job_root(a_dir, stage, task)
        if root is None or not _clean(root):
            continue
        before = _ignored(root)
        if before is None:  # cannot list the ignored files: a run here could not be undone
            continue
        store = tempfile.mkdtemp(prefix="task-tree-")
        try:
            stats = _snapshot(root, before, store)
            try:
                results = run_in(root, cmds)
            finally:
                _restore(root, before, store, stats)
        finally:
            shutil.rmtree(store, ignore_errors=True)
        for cmd, rc, _secs, _text in results:
            if rc not in bad_rcs:
                verdict[cmd] = verdict.get(cmd, False) or bool(rc)
    return verdict
