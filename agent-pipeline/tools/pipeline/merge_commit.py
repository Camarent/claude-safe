"""The commit half of a ladder close (merge_wave --close-batch): the main checkout's changed paths,
the refusal checks and the commit of --files."""

import os

from . import gitx, worktree_base, worktree_merge
from .configuration import work_branch

PORCELAIN_MIN_RECORD = 4  # `XY name`: two status letters, a space and at least one name character


def _status_entries(path, nested) -> list[tuple[str, list[str]]]:
    """(XY, names) per changed entry of checkout PATH, from `git status --porcelain -z --untracked-files=all`: raw names
    (no quoting, a new folder lists its files), a rename carries its new and its old name. Untracked nested repos (NESTED),
    linked worktrees of PATH itself and wt.py's links do not count."""
    recs = gitx.run(path, "status", "--porcelain", "-z", "--untracked-files=all").stdout.split("\0")
    skip = {n.rstrip("/") for n in nested} | {n for n in worktree_base.LINK if os.path.islink(os.path.join(path, n))}
    entries: list[tuple[str, list[str]]] = []
    i = 0
    while i < len(recs):
        rec = recs[i]
        i += 1
        if len(rec) < PORCELAIN_MIN_RECORD:  # the empty tail after the last NUL
            continue
        xy, names = rec[:2], [rec[3:]]
        if "R" in xy or "C" in xy:  # -z: the old name follows as its own record
            names.append(recs[i])
            i += 1
        if xy == "??" and (names[0].rstrip("/") in skip or worktree_base.is_own_worktree(path, names[0])):
            continue
        entries.append((xy, names))
    return entries


def dirty_paths(repo, nested) -> list[str]:
    """Changed paths of the main checkout REPO, and of each nested repo as `<nested>/<path>`."""
    out = [p for _, names in _status_entries(repo, nested) for p in names]
    for n in nested:
        p = os.path.join(repo, n)
        out += [f"{n}/{x}" for _, names in _status_entries(p, []) for x in names]
    return out


def _commit_files(repo, nested, files, subject) -> list[str]:
    """Commit FILES only (paths of REPO or `<nested>/<path>`), each in its own repo, with SUBJECT. Groups commit in sorted
    order, the main repo ("") first. -> the repos that got a commit. A git failure raises RuntimeError naming the repos
    committed before it."""
    groups: dict[str, list[str]] = {}
    for f in files:
        n = next((x for x in nested if f.startswith(x + "/")), "")
        groups.setdefault(n, []).append(f[len(n) + 1 :] if n else f)
    done: list[str] = []
    for n, rels in sorted(groups.items()):
        d = os.path.join(repo, n) if n else repo
        # a path staged as removed (`git rm`, or the old name of `git mv`) has no file to add: it is only committed
        gone = {names[-1] for xy, names in _status_entries(d, []) if xy[0] in "DR"}
        try:
            adds = [r for r in rels if r not in gone]
            if adds:
                gitx.out(d, "add", "--", *adds)
            gitx.out(d, "commit", "-q", "-m", subject, "--", *rels)
        except RuntimeError as e:
            raise RuntimeError(f"{e}. Commits made before the failure: {', '.join(done) or 'none'}") from e
        done.append(n or ".")
    return done


def tree_blocker(repo, cfg, stage, files, nested) -> tuple[list[str], str]:
    """The --files paths that have a change to commit, and why the main checkout cannot be committed ('' when it can)."""
    want = work_branch(cfg, stage)
    cur = gitx.out(repo, "branch", "--show-current", check=False)
    if cur != want:
        return [], f"main checkout {repo} is on `{cur}`, not `{want}`: check it out, nothing committed"
    dirty = dirty_paths(repo, nested)
    stray = [p for p in dirty if p not in files]
    if stray:
        return [], "uncommitted changes outside --files: " + ", ".join(stray[:8]) + ". Nothing committed."
    return [f for f in files if f in dirty], ""


def commit_step(repo, nested, pending, subject, lines) -> str:
    """Commit PENDING with SUBJECT and append the report lines to LINES. -> '' or the BLOCKED text (bad subject, git failure)."""
    if not pending:
        return ""
    if not worktree_merge.subject_ok(subject):
        return f"--subject must look like `<type>(<area>): <what>`: {subject!r}. Nothing committed."
    try:
        lines += [f"committed in {r}: {subject}" for r in _commit_files(repo, nested, pending, subject)]
    except RuntimeError as e:
        return f"commit failed: {e}"
    return ""
