"""The name of the files of a checkout, for the gate-run record (gate_record.py): equal names, equal files. Git is asked through a temp index, so the
real index is never touched. Nothing here raises on a git error: a failure means "no name" (None)."""

import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from . import worktree_base
from .gitx import try_run

INDEX_NAME = "index"
GITLINK_MODE = "160000"  # the mode of a submodule in the output of `git ls-files -s`


def git_text(cwd, *args, env=None):
    """git -C cwd args -> stdout (str) on exit 0, else None; a timeout, a missing git or a failed call is None."""
    r = try_run(cwd, *args, env=env)
    return r.stdout.strip() if r and r.returncode == 0 else None


def tree_hash(cwd) -> str | None:
    """Name of the repo state at cwd -> str, or None (not a repo, any git error, a submodule with changes, or an untracked file that is not
    ignored: a tracked-only scan passes over it, so its green would not hold once it is committed).
    The tracked files count, ignored ones included. A repo with nested repos gives a digest over its own tree and each
    nested state (same rules), so a change the root tree cannot see changes the name."""
    top = git_text(cwd, "rev-parse", "--show-toplevel")
    submodules = _submodules(top) if top else None
    if submodules is None:
        return None
    nested = sorted(worktree_base.nested_repos(top))
    parts = [_own_tree(top, nested)]
    for rel in nested:
        sub = tree_hash(os.path.join(top, rel))
        parts.append(sub and f"{rel}:{sub}")
    if None in parts:
        return None
    return hashlib.sha256("\n".join(map(str, parts + submodules)).encode("utf-8")).hexdigest() if nested or submodules else parts[0]


def _submodules(top) -> list[str] | None:
    """-> for each submodule that the index of TOP names, at any depth and in any folder, its path and whether it is checked out. None when one is not at
    the commit of the index or has a changed or untracked file, and when git cannot say. Git is asked, not the folder walk of nested_repos, which passes
    over some folders."""
    listed = git_text(top, "ls-files", "-s", "-z")
    if listed is None:
        return None
    found = []
    for entry in listed.split("\0"):
        if not entry.startswith(GITLINK_MODE):
            continue
        named, path = entry.split("\t", 1)
        sub = os.path.join(top, path)
        if not os.path.lexists(os.path.join(sub, ".git")):
            found.append(f"{path}: not checked out")
            continue
        own = git_text(sub, "rev-parse", "--show-toplevel")
        if not own or os.path.realpath(own) != os.path.realpath(sub) or head(sub) != named.split()[1]:
            return None
        inner = _submodules(sub)
        if inner is None or git_text(sub, "status", "--porcelain", "--ignore-submodules=none") != "":
            return None
        found += [f"{path}: checked out", *(f"{path}/{text}" for text in inner)]
    return found


def _paths(top, *args) -> list[str] | None:
    """`git ls-files -z ARGS` in TOP -> the paths, or None on a git error."""
    r = try_run(top, "ls-files", "-z", *args)
    return [p for p in r.stdout.split("\0") if p] if r and r.returncode == 0 else None


def _file_state(path) -> bytes:
    """The mode and content of the file or link at PATH; b"" when it is gone or a folder."""
    try:
        data = os.fsencode(os.readlink(path)) if os.path.islink(path) else Path(path).read_bytes()
        return str(os.lstat(path).st_mode).encode() + hashlib.sha256(data).digest()
    except OSError:
        return b""


def tree_state(cwd) -> str | None:
    """Digest of the files of the repo at cwd and of the repos nested in it, as they are on disk: equal before and after a run when it changed none.
    Untracked files count too, ignored ones do not. "" in no repo; None on a git error (nothing is known)."""
    top = git_text(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return ""
    digest = hashlib.sha256()
    for rel in ("", *sorted(worktree_base.nested_repos(top))):
        repo = os.path.join(top, rel)
        index, changed = git_text(repo, "ls-files", "-s"), _paths(repo, "--modified", "--others", "--exclude-standard")
        if index is None or changed is None:
            return None
        digest.update(f"{rel}\0{index}\0".encode())
        for path in changed:
            digest.update(os.fsencode(path) + b"\0" + _file_state(os.path.join(repo, path)))
    return digest.hexdigest()


def _is_link_view(path) -> bool:
    """True for a symlink wt.py puts into a job worktree: a shared folder (worktree_base.LINK) or a view of another repo."""
    return os.path.islink(path) and (os.path.basename(path) in worktree_base.LINK or os.path.exists(os.path.join(path, ".git")))


def _is_aside(top, nested, path) -> bool:
    """True for an untracked PATH of TOP that is no work of TOP: a repo of NESTED, a linked worktree of TOP itself or a link view."""
    return path.rstrip("/") in nested or worktree_base.is_own_worktree(top, path) or _is_link_view(os.path.join(top, path))


def _own_tree(top, nested) -> str | None:
    """Tree sha of the files of the repo at TOP (NESTED repos and its own linked worktrees aside) -> str, or None (untracked file, git error)."""
    untracked = _paths(top, "--others", "--exclude-standard")
    ignored = _paths(top, "--cached", "--ignored", "--exclude-standard")
    if untracked is None or ignored is None or any(not _is_aside(top, nested, p) for p in untracked):
        return None
    tmp = tempfile.mkdtemp(prefix="gate-tree-")
    try:
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tmp, INDEX_NAME)}
        if git_text(top, "add", "-A", env=env) is None:
            return None
        tracked = [p for p in ignored if os.path.lexists(os.path.join(top, p))]  # `add -A` leaves them out of a new index
        if tracked and git_text(top, "--literal-pathspecs", "add", "-f", "--", *tracked, env=env) is None:
            return None
        return git_text(top, "write-tree", env=env) or None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def head(cwd):
    return git_text(cwd, "rev-parse", "HEAD")


def is_clean(cwd) -> bool:
    """True when no tracked file of the repo at cwd, or of a repo nested in it, differs from its last commit; False too when git cannot say.
    Untracked files are the matter of tree_hash, which gives such a tree no name."""
    top = git_text(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return False
    asked = ("status", "--porcelain", "--untracked-files=no", "--ignore-submodules=none")
    return all(git_text(os.path.join(top, rel), *asked) == "" for rel in ("", *worktree_base.nested_repos(top)))
