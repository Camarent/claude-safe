"""Refresh a job worktree onto its stage branch: rebase, pick commits, skip dirty paths, report conflicts (moved out of worktree)."""

import contextlib
import fnmatch
import os
import shlex
import subprocess

from . import gitx, shared_lists, worktree_base, worktree_marks, worktree_merge
from .configuration import (
    DOC_PATHS,
    DOCS_WAVE_DIR,
    GIT_LONG_TIMEOUT_S,
    PICK_BACKUP_REF,
    PICK_CHECKOUT_CMD,
    PICK_CHECKOUT_SEP,
    PICK_CONFLICT_HINT,
    UNTRACKED_BACKUP_SUFFIX,
)


class RefreshConflictError(RuntimeError):
    """A rebase that failed and was aborted. `files`: the unmerged paths (may be empty on a timeout), `path`: the job worktree, `base`: the branch the rebase targeted, `commits`: the job's own commits not on base ({sha, subject, doc_only}, oldest first), `rebasing`: the abort failed and the job worktree is still mid-rebase (no commits listed then)."""

    def __init__(self, msg, files, path, base, commits=(), rebasing=False, commits_unknown=False):
        super().__init__(msg)
        self.files = files
        self.path = path
        self.base = base
        self.commits = list(commits)
        self.rebasing = rebasing
        self.commits_unknown = commits_unknown  # the commit list timed out: [] then means unknown, not none


def refresh(a_dir, stage, task, discard=False) -> dict[str, list]:
    """Before a retry: rebase the job branch of every repo in the manifest onto its recorded base (the stage branch), so the retry sees merges that landed after the first dispatch. `discard`: first drop uncommitted files (a retry after BLOCKED starts clean). -> {"rebased": [...], "discarded": [...]}; RefreshConflictError (a RuntimeError; rebase aborted, nothing resolved) on a conflict: that repo and the ones rebased before it go back to their old tips, with the files set aside, so the job never spans two bases unseen."""
    info = worktree_base.live_job(a_dir, stage, task)
    res: dict[str, list] = {"rebased": [], "discarded": []}
    if not info:
        return res
    if worktree_marks.is_merged(a_dir, stage, task) and not worktree_merge.empty_job(
        a_dir, stage, task, by_commits=True
    ):  # own commits already on the stage branch (squash): replaying them would only conflict or re-apply; an empty job still rebases
        worktree_marks.mark_merged(a_dir, stage, task)
        return res
    _cfg, repo, _root, _b = worktree_base.layout(a_dir, stage, task)
    moved: list[tuple[str, str, list[str]]] = []  # (worktree, tip before its rebase, files set aside) of each repo rebased so far
    for rel, path in worktree_base.job_worktrees(info).items():
        src = repo if rel == os.path.basename(repo) else os.path.join(repo, rel)
        if _skip_dirty(path, rel, discard, res):
            continue
        base = worktree_base.base_branch(src, info["base"])
        if base == "HEAD" or worktree_base.git(path, "rev-list", "--count", f"HEAD..{base}", check=False) in ("", "0"):
            continue
        # own commits all already on the stage branch under another sha (cherry-pick, merge fix): the patch-id test drops them, nothing is replayed
        if worktree_base.git(path, "rev-list", "--count", f"{base}..HEAD", check=False) not in ("", "0") and (
            worktree_base.git(path, "rev-list", "--count", "--cherry-pick", "--right-only", f"{base}...HEAD", check=False) == "0"
        ):
            continue
        tip = worktree_base.git(path, "rev-parse", "HEAD").strip()
        aside = _set_aside_colliding(path, base)
        try:
            _rebase_job(path, rel, base, info["branch"])
        except RefreshConflictError as conflict:  # its own files go back too, unless its rebase could not be aborted
            _take_back(moved if conflict.rebasing else [*moved, (path, tip, aside)])
            raise
        moved.append((path, tip, aside))
        res["rebased"].append(rel)
    return res


def _sh(name):
    """NAME as one shell word: unchanged when it holds only letters (any script), digits and `._/-`, else single-quoted (shlex.quote), so a pasted command never splits or runs part of a file name."""
    return name if name.translate({ord(c): None for c in "._/-"}).isalnum() else shlex.quote(name)


def pick_commits(a_dir, stage, task, shas) -> dict[str, list]:
    """retry --pick: rebuild the main repo's job branch from its stage tip: the old tip is kept as a backup ref, the branch is reset to the tip and `shas` are cherry-picked in the given order. Every sha must be an own commit of the job (base..HEAD); one that is not is refused before any write. A failed cherry-pick is aborted (no pick state left) and the branch is reset back to the old tip, so no own commit is lost; the RuntimeError names the old tip and its backup ref. -> {"discarded": [...], "picked": [...]}"""
    info = worktree_base.live_job(a_dir, stage, task)
    if not info:
        raise RuntimeError(f"no live job for {task}: nothing to pick from")
    _cfg, repo, _root, _b = worktree_base.layout(a_dir, stage, task)
    rel = os.path.basename(repo)
    path = worktree_base.job_worktrees(info).get(rel)
    if not path:
        raise RuntimeError(f"{task} has no job worktree for {rel}: nothing to pick from")
    base = worktree_base.base_branch(repo, info["base"])
    own = _own_commits(path, base)
    if own is None:
        raise RuntimeError(f"the job commits of {info['branch']} could not be listed (git timed out): nothing picked")
    own_shas = {c["sha"] for c in own}
    full = []
    for s in shas:
        sha = worktree_base.git(path, "rev-parse", "--verify", "--quiet", f"{s}^{{commit}}", check=False)
        if sha not in own_shas:
            raise RuntimeError(f"--pick refused: {s} is not a commit of {info['branch']} on top of {base} (nothing reset)")
        full.append(sha)
    res: dict[str, list] = {"discarded": [], "picked": []}
    old = worktree_base.git(path, "rev-parse", "HEAD")
    ref = f"{PICK_BACKUP_REF}/{old}"
    worktree_base.git(path, "update-ref", ref, old)  # the old tip survives the reset below
    _skip_dirty(path, rel, True, res)  # uncommitted leftovers of the dead dev go (logged)
    _set_aside_colliding(path, base)  # the dev's untracked files that base adds would block the reset and the picks
    worktree_base.git(path, "reset", "--hard", "-q", base)
    for sha in full:
        r = gitx.run(path, "cherry-pick", sha, timeout=GIT_LONG_TIMEOUT_S)
        if r.returncode and not _resolve_pick(path):
            why = (r.stdout + r.stderr).strip()[-300:]
            checkouts = [
                PICK_CHECKOUT_CMD.format(path=_sh(path), sha=sha, file=_sh(f)) for f in sorted(_unmerged_stages(path))
            ]  # the conflicts left after the trivial ones were staged
            with contextlib.suppress(subprocess.SubprocessError):
                gitx.run(path, "cherry-pick", "--abort", timeout=GIT_LONG_TIMEOUT_S)
            worktree_base.git(path, "reset", "--hard", "-q", old)  # the picks made so far go back too: the branch is on its old tip again
            hint = PICK_CONFLICT_HINT.format(checkouts=PICK_CHECKOUT_SEP.join(checkouts)) if checkouts else ""
            raise RuntimeError(
                f"cherry-pick of {sha} onto {base} in {rel} failed (aborted, not resolved): {why}. The branch is back on its old tip {old}, also kept as {ref}{hint}"
            )
        res["picked"].append(sha)
    return res


def _unmerged_stages(path) -> dict[str, dict[int, str]]:
    """-> {file: {stage: blob sha}} of the unmerged index entries of the job worktree `path` (stage 1 base, 2 ours = the stage, 3 theirs = the picked commit)."""
    stages: dict[str, dict[int, str]] = {}
    for ln in worktree_base.git(path, "ls-files", "-u", "-z").split("\0"):  # -z: names come back raw, not C-quoted
        if not ln:
            continue
        meta, name = ln.split("\t", 1)
        blob, stage = meta.split()[1:]  # meta: "<mode> <blob> <stage>"
        stages.setdefault(name, {})[int(stage)] = blob
    return stages


def _resolve_pick(path) -> bool:
    """Finish a failed cherry-pick in `path` when every conflict is trivial: a file whose two sides hold the same blob is staged as it is; shared list files are merged by shared_lists; a pick that leaves nothing to commit (the stage has its change already) is skipped. -> True when the pick is finished; False leaves the cherry-pick as it is (the caller aborts it)."""
    stages = _unmerged_stages(path)
    if not stages and gitx.run(path, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return False  # no conflict and a dirty tree: not a trivial pick, nothing to finish here
    real = [name for name, s in stages.items() if s.get(2) is None or s.get(2) != s.get(3)]
    for name in stages.keys() - set(real):
        worktree_base.git(path, "add", "--", name)  # the trivial ones are staged even when a real conflict stays: the abort message names only the real ones
    if real and not shared_lists.resolve(path):
        return False
    action = "--continue" if gitx.run(path, "diff", "--cached", "--quiet").returncode else "--skip"
    return gitx.run(path, "-c", "core.editor=true", "cherry-pick", action, timeout=GIT_LONG_TIMEOUT_S).returncode == 0


def _tracked_edits(path, rel) -> list[str]:
    """-> "rel: status" for each uncommitted tracked edit of the job worktree `path` (untracked files are not edits)."""
    dirty = worktree_base.git(path, "status", "--porcelain", check=False)
    return [f"{rel}: {ln.strip()}" for ln in dirty.splitlines() if not ln.startswith("??")]


def dirty_tracked(a_dir, stage, task) -> list[str]:
    """-> "rel: status" for each uncommitted tracked edit in the job worktrees of a live task, before any write; [] when the task has no live job."""
    info = worktree_base.live_job(a_dir, stage, task)
    if not info:
        return []
    return [edit for rel, path in worktree_base.job_worktrees(info).items() for edit in _tracked_edits(path, rel)]


def _skip_dirty(path, rel, discard, res) -> bool:
    """True when the job worktree has uncommitted work to keep (a live dev: a rebase would fail on it). `discard`: reset the tracked edits and record them in res["discarded"]. Untracked files (the dev's new files, the LINK symlinks) stay: a retry keeps them."""
    dirty = worktree_base.git(path, "status", "--porcelain", check=False)
    if not dirty:
        return False
    if not discard:
        return True
    edits = _tracked_edits(path, rel)  # listed before the reset: the reset empties the status
    worktree_base.git(path, "reset", "--hard", "-q")
    res["discarded"] += edits
    return False


def _set_aside_colliding(path, base) -> list[str]:
    """Rename the dev's untracked files that `base` adds (same path) to `<path><UNTRACKED_BACKUP_SUFFIX>` (a numbered name when that is taken): the dev's file is kept, and the rebase or reset does not refuse on it. -> the renamed paths."""
    added = worktree_base.git(path, "diff", "--name-only", "--diff-filter=A", "HEAD", base, check=False).split()
    moved = []
    for rel_file in added:
        src = os.path.join(path, rel_file)
        if not os.path.lexists(src) or os.path.isdir(src):
            continue
        dst, n = src + UNTRACKED_BACKUP_SUFFIX, 1
        while os.path.lexists(dst):
            n += 1
            dst = f"{src}{UNTRACKED_BACKUP_SUFFIX}-{n}"
        os.rename(src, dst)
        moved.append(os.path.relpath(dst, path))
    return moved


def _take_back(moved) -> None:
    """Undo the rebases of MOVED (see refresh): each branch back on its old tip, each file set aside back in its place."""
    for path, tip, aside in moved:
        worktree_base.git(path, "reset", "--hard", "-q", tip)
        for name in aside:
            backup = os.path.join(path, name)
            os.rename(backup, backup[: backup.rindex(UNTRACKED_BACKUP_SUFFIX)])


def _rebase_job(path, rel, base, branch) -> None:
    """Rebase the job worktree `path` onto `base`; on a conflict or a timeout abort the rebase and raise RefreshConflictError."""
    try:
        r = gitx.run(path, "rebase", base, timeout=GIT_LONG_TIMEOUT_S)
        while r.returncode and shared_lists.resolve(path):  # one round per commit that clashes in a list file
            action = "--continue" if gitx.run(path, "diff", "--cached", "--quiet").returncode else "--skip"
            r = gitx.run(path, "-c", "core.editor=true", "rebase", action, timeout=GIT_LONG_TIMEOUT_S)
        failed, why = r.returncode, (r.stdout + r.stderr).strip()[-300:]
    except subprocess.TimeoutExpired:  # git may still hold the rebase state: abort it below, then report
        failed, why = True, f"timed out after {GIT_LONG_TIMEOUT_S} s"
    if not failed:
        return
    files = worktree_base.git(path, "diff", "--name-only", "--diff-filter=U", check=False).split()  # the unmerged paths, read before the abort clears them
    if not _abort_rebase(path):  # still mid-rebase: base..HEAD would list a partial pick, so list nothing
        raise RefreshConflictError(
            f"rebase of {branch} onto {base} in {rel} conflicts or hangs, and the abort left the rebase in place: {why}", files, path, base, rebasing=True
        )
    commits = _own_commits(path, base)  # the abort leaves HEAD on the job branch (_abort_rebase checks it), so base..HEAD is the job's own work
    raise RefreshConflictError(
        f"rebase of {branch} onto {base} in {rel} conflicts or hangs (aborted, not resolved): {why}",
        files,
        path,
        base,
        commits or (),
        commits_unknown=commits is None,
    )


def _rebase_state(path) -> bool:
    """True while git keeps a rebase in progress in the job worktree `path`."""
    for name in ("rebase-merge", "rebase-apply"):
        try:
            p = gitx.run(path, "rev-parse", "--path-format=absolute", "--git-path", name).stdout.strip()
        except subprocess.TimeoutExpired:  # state unknown: treat as still in progress
            return True
        if p and os.path.exists(p):
            return True
    return False


def rebased_onto(path, sha) -> bool:
    """True when the job worktree `path` is on a branch that holds `sha`, with no rebase left in progress."""
    if _rebase_state(path) or gitx.try_out(path, "symbolic-ref", "-q", "HEAD") is None:
        return False
    return gitx.try_out(path, "merge-base", "--is-ancestor", sha, "HEAD") is not None


def lost_commits(path, onto, tip) -> list[str]:
    """-> the subjects of the job's own commits (`tip` not on `onto`, patch-equal and merge commits aside) that HEAD no longer holds.
    A rebase keeps author, author date and subject, so a commit is matched on those."""

    def log(*revs):
        return gitx.out(path, "log", "--no-merges", "--format=%an <%ae> %at%x09%s", *revs).splitlines()

    kept = log(f"{onto}..HEAD")
    lost = []
    for commit in log("--cherry-pick", "--right-only", f"{onto}...{tip}"):
        if commit in kept:
            kept.remove(commit)
        else:
            lost.append(commit.split("\t", 1)[1])
    return lost


def abort_leftover(path) -> None:
    """Abort a rebase left in progress in the job worktree `path` (a merger that ended mid-rebase)."""
    if _rebase_state(path):
        _abort_rebase(path)


def abort_leftovers(a_dir, stage, task) -> None:
    """`abort_leftover` for every job worktree of a live task."""
    info = worktree_base.live_job(a_dir, stage, task)
    for path in worktree_base.job_worktrees(info).values() if info else ():
        abort_leftover(path)


def _abort_rebase(path) -> bool:
    """Leave no rebase state in `path`: `--abort` restores the branch; when that fails or times out, `--quit` drops the state alone. -> True when no rebase state is left and HEAD is on a branch (`--quit` keeps a detached HEAD at the partial pick, so base..HEAD would omit the job's commits)."""
    for action in ("--abort", "--quit"):
        with contextlib.suppress(subprocess.SubprocessError):
            gitx.run(path, "rebase", action, timeout=GIT_LONG_TIMEOUT_S)
        if not _rebase_state(path):
            try:
                return gitx.run(path, "symbolic-ref", "-q", "HEAD").returncode == 0
            except subprocess.TimeoutExpired:
                return False
    return False


def _is_doc_path(path) -> bool:
    """A docs path of the project (pipeline.json DOC_PATHS globs, or under DOCS_WAVE_DIR)."""
    return any(fnmatch.fnmatch(path, g) for g in (*DOC_PATHS, DOCS_WAVE_DIR + "*"))


def _own_commits(path, base) -> list[dict] | None:
    """The job's own commits not on `base`, oldest first: {sha, subject, doc_only}; doc_only: every file the commit touches is a docs path. A git timeout gives None (unknown)."""
    try:
        shas = gitx.run(path, "rev-list", "--reverse", f"{base}..HEAD").stdout.split()
        out = []
        for sha in shas:
            subject = gitx.run(path, "log", "-1", "--format=%s", sha).stdout.strip()
            files = gitx.run(path, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).stdout.split()
            out.append({"sha": sha, "subject": subject, "doc_only": bool(files) and all(_is_doc_path(f) for f in files)})
        return out
    except subprocess.TimeoutExpired:
        return None


def refresh_stale(a_dir, stage, tasks) -> tuple[list, dict]:
    """Before merge-b<k>: rebase every task's job branch whose base is not an ancestor of the stage tip (a lead fix or an earlier wave landed after it was cut) and whose work is not on the stage branch yet. -> (refreshed task ids, {task: reason} for rebases that conflicted, left as they were: the merge then reports the conflict)."""
    done: list[str] = []
    failed: dict[str, str] = {}
    for t in tasks:
        if worktree_marks.is_merged(a_dir, stage, t):
            continue
        try:
            if refresh(a_dir, stage, t)["rebased"]:
                done.append(t)
        except RuntimeError as e:
            failed[t] = str(e)
    return done, failed
