"""Job worktree base: git helpers, nested repo discovery, job layout and manifest. Split from worktree.py."""

import contextlib
import fcntl
import json
import os
import pathlib
from collections.abc import Generator

from . import gitx, util
from .configuration import (
    GIT_LONG_TIMEOUT_S,
    JOB_BRANCH_PREFIX,
    NESTED_REPO_MAX_DEPTH,
    WORK_DIR,
    project,
    repo_dir,
)

SKIP = ("node_modules", "target", WORK_DIR, ".cache", "dist", ".wt", ".venv", "__pycache__", ".code-index", "vendor")


LINK = ("node_modules",)
GITFILE_PREFIX = "gitdir:"  # the start of a `.git` file: the path of the git folder follows it


def git(repo, *args, check=True) -> str:
    return gitx.out(repo, *args, timeout=GIT_LONG_TIMEOUT_S, check=check)


def exclude_link(root, name) -> None:
    """Make git ignore the pipeline-made symlink NAME in ROOT: a `name/` rule of the project's .gitignore matches a directory only, so `git add -A` would commit the link (an absolute, machine-local target). Appends NAME (no trailing slash) to the exclude file of the checkout (`git rev-parse --git-path info/exclude`); idempotent."""
    path = git(root, "rev-parse", "--git-path", "info/exclude")
    path = path if os.path.isabs(path) else os.path.join(root, path)
    old = pathlib.Path(path).read_text(encoding="utf-8") if os.path.isfile(path) else ""
    if name in old.splitlines():
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pathlib.Path(path).write_text(old + ("" if not old or old.endswith("\n") else "\n") + name + "\n", encoding="utf-8")


def _looks_like_repo(root) -> bool:
    """True when ROOT/.git is a repo folder (has HEAD) or a gitfile (`gitdir: ...`); no git call."""
    dot = os.path.join(root, ".git")
    if os.path.isdir(dot):
        return os.path.isfile(os.path.join(dot, "HEAD"))
    try:
        return pathlib.Path(dot).read_text(encoding="utf-8", errors="replace").startswith(GITFILE_PREFIX)
    except OSError:
        return False


def _stray_ignored(repo, root) -> bool:
    """True when ROOT is git-ignored by REPO and its `.git` is a stray empty folder or file, not a valid repository. A real repo stays nested even when an exclude lists it, and costs no git call. Any git error (REPO not a repo): False, the old behaviour."""
    if _looks_like_repo(root):
        return False
    return bool(gitx.ignored(repo, [os.path.relpath(root, repo)]))


def _common_dir(root) -> str:
    """-> the real path of the git folder that the checkout ROOT shares with its linked worktrees, "" when ROOT is no checkout; no git call."""
    dot = os.path.join(root, ".git")
    if os.path.isdir(dot):
        return os.path.realpath(dot)
    try:
        text = pathlib.Path(dot).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if not text.startswith(GITFILE_PREFIX):
        return ""
    own = os.path.realpath(os.path.join(root, text[len(GITFILE_PREFIX) :].strip()))
    parent = os.path.dirname(own)
    return os.path.dirname(parent) if os.path.basename(parent) == "worktrees" else own  # <common>/worktrees/<name>; a submodule has its own folder


def is_own_worktree(repo, rel) -> bool:
    """True when the checkout at REL in REPO is a linked worktree of REPO's own repository (an agent or job checkout), not another repo."""
    common = _common_dir(repo)
    return bool(common) and _common_dir(os.path.join(repo, rel)) == common


def nested_repos(repo) -> list[str]:
    """Relative paths of the other git repos nested in `repo` (checkouts_in without the linked worktrees of `repo` itself)."""
    return [n for n in checkouts_in(repo) if not is_own_worktree(repo, n)]


def checkouts_in(repo) -> list[str]:
    """Relative paths of the git checkouts in `repo` (depth <= 3), its own linked worktrees included, not the repo itself.
    A git-ignored dir whose `.git` is a stray empty folder or file (no valid repo) is neither returned nor walked, and so is one
    a sandboxed session planted: a git call there answers for the checkout around it."""
    found = []
    base = repo.rstrip(os.sep).count(os.sep)
    for root, dirs, _ in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP]
        if root != repo and (".git" in dirs or os.path.isfile(os.path.join(root, ".git"))):
            if not gitx.is_planted(os.path.join(root, ".git")) and not _stray_ignored(repo, root):
                found.append(os.path.relpath(root, repo))
            dirs[:] = []
        dirs[:] = [d for d in dirs if d != ".git"]  # seen for the check above; never walk into the repo's own object store
        if root.count(os.sep) - base >= NESTED_REPO_MAX_DEPTH:  # a repo at the max depth is found above; nothing is searched below it
            dirs[:] = []
    return found


def nested_repo_of(path, repos) -> str:
    """-> the relative dir in REPOS (nested_repos of a repo) that is the longest proper ancestor dir of the repo-relative PATH, else ""."""
    parts = path.rstrip("/").split("/")[:-1]
    for n in range(len(parts), 0, -1):
        sub = "/".join(parts[:n])
        if sub in repos:
            return sub
    return ""


def base_branch(repo, want) -> str:
    return want if git(repo, "rev-parse", "--verify", "--quiet", want, check=False) else "HEAD"


def _catch_up(repo, path, want) -> None:
    """A reused worktree whose branch is a clean ancestor of `want` (no commits of its own, base moved on, e.g. after a wave merge): fast-forward it, so a retry sees the merged tree. Rework branches with own commits or uncommitted changes stay as they are."""
    base = base_branch(repo, want)
    if git(path, "status", "--porcelain", check=False):
        return
    anc = gitx.run(path, "merge-base", "--is-ancestor", "HEAD", base, timeout=GIT_LONG_TIMEOUT_S)
    if anc.returncode:  # the branch holds commits `want` lacks: keep it
        return
    head, tip = git(path, "rev-parse", "HEAD", check=False), git(repo, "rev-parse", base, check=False)
    if head and tip and head != tip:
        git(path, "merge", "--ff-only", base, check=False)


def add(repo, path, branch, want) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        _catch_up(repo, path, want)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if git(repo, "rev-parse", "--verify", "--quiet", branch, check=False):
        git(repo, "worktree", "add", path, branch)  # branch left by an earlier run: reuse it
    else:
        git(repo, "worktree", "add", "-b", branch, path, base_branch(repo, want))


def job_worktrees(info) -> dict[str, str]:
    """-> {rel: path} of the manifest entry's repos without symlinks: a link is a link_private view of the main checkout, never a job worktree."""
    return {rel: path for rel, path in info["repos"].items() if not os.path.islink(path)}


def layout(a_dir, stage, task) -> tuple[dict, str, str, str]:
    cfg = project(a_dir)
    repo = os.path.abspath(repo_dir(a_dir, cfg))
    root = os.path.join(os.path.abspath(a_dir), ".wt", stage, task, os.path.basename(repo))
    state = os.path.join(os.path.dirname(root), ".branch")
    text = pathlib.Path(state).read_text().strip() if os.path.isfile(state) else ""
    branch = text or f"{JOB_BRANCH_PREFIX}{stage}-{task}"  # an empty file (torn write) is no branch name
    return cfg, repo, root, branch


def unique_branch(repo, stage, task, nested) -> str:
    """`job/<stage>-<task>`, with -2, -3 ... added while a branch of that name exists in the repo or a nested repo (a leftover or a reused stage name)."""
    repos = [repo, *[os.path.join(repo, r) for r in nested]]
    n, name = 1, f"{JOB_BRANCH_PREFIX}{stage}-{task}"
    while any(git(r, "rev-parse", "--verify", "--quiet", name, check=False) for r in repos):
        n += 1
        name = f"{JOB_BRANCH_PREFIX}{stage}-{task}-{n}"
    return name


def _manifest(a_dir, stage) -> str:
    return os.path.join(os.path.abspath(a_dir), ".wt", stage, "manifest.json")


def read_manifest(a_dir, stage) -> dict:
    """The persisted structure of a stage's job worktrees: {task: {branch, base, root, repos: {relpath: path}}}. No file -> {}; a file that does not parse is an error (an empty dict would forget every job)."""
    p = _manifest(a_dir, stage)
    if not os.path.isfile(p):
        return {}
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError(f"manifest {p} unreadable ({e}): restore it or remove the stage's .wt folder") from e


@contextlib.contextmanager
def manifest_lock(a_dir, stage) -> Generator[None]:
    """Exclusive lock around a manifest read-modify-write (create and remove may run in two processes)."""
    p = _manifest(a_dir, stage) + ".lock"
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def live_job(a_dir, stage, task) -> dict | None:
    """The manifest entry of a task whose job worktree still exists on disk, else None."""
    info = read_manifest(a_dir, stage).get(task)
    return info if info and os.path.isdir(info["root"]) else None


def write_manifest(a_dir, stage, data) -> None:
    p = _manifest(a_dir, stage)
    if data:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        util.write_text(p, json.dumps(data, indent=1))
    elif os.path.isfile(p):
        os.remove(p)
