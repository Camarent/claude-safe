"""Release and work branch detection from git, with the per-process caches."""

import fnmatch
import os

from .defaults import PROJECT_DEFAULTS
from .limits import GIT_QUICK_TIMEOUT_S

GIT_DIR_FIELDS = 2  # `git rev-parse --git-dir --git-common-dir` prints one line each

MASTER_BRANCH = "master"  # the long-lived release branch a stage squash-merges into (the last release-branch candidate)
DEFAULT_BRANCH_CANDIDATES = (
    "main",
    MASTER_BRANCH,
)  # release branch detection order after origin/HEAD and init.defaultBranch; the last one is also the answer outside a git repo


def _git_out(repo, *args):
    from pipeline import gitx  # local: gitx imports this package

    return gitx.try_text(repo, *args, timeout=GIT_QUICK_TIMEOUT_S).strip()


def _has_branch(repo, name):
    return bool(name) and bool(
        _git_out(repo, "rev-parse", "--verify", "-q", f"refs/heads/{name}") or _git_out(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{name}")
    )


JOB_BRANCH_PREFIX = "job/"
MASTER_BRANCH_NAME = "master"  # the release branch name the landing message of a landed stage names
MERGE_TREE_MIN_GIT = (2, 38)  # `git merge-tree --write-tree` (worktree._unmerged) needs this git version


def _current_branch_guess(repo, cfg) -> str:
    """-> the current branch of REPO when it is not a pipeline branch; for a pipeline branch, the one other local non-pipeline branch if there is exactly one; else ""."""
    cur = _git_out(repo, "symbolic-ref", "--short", "-q", "HEAD")
    if not cur:
        return ""
    if not _is_pipeline_branch(cfg, cur):
        return cur
    # HEAD is a stage/job branch: the release branch is the one other local branch, else the user must say
    others = [b for b in _git_out(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").split() if not _is_pipeline_branch(cfg, b)]
    return others[0] if len(others) == 1 else ""


def release_guess(repo, cfg) -> tuple[str, bool]:
    """-> (release branch, True when it is only the last-resort default and may not exist) for REPO: cfg `branch_release` when set by the user; else origin/HEAD, `init.defaultBranch` (if it exists), the first existing of DEFAULT_BRANCH_CANDIDATES, the current branch; the last candidate outside a git repo."""
    if cfg.get("branch_release") and not cfg.get("_release_detected"):
        return cfg["branch_release"], False
    head = _git_out(repo, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    if head.startswith("refs/remotes/origin/"):
        return head[len("refs/remotes/origin/") :], False
    if _has_branch(repo, d := _git_out(repo, "config", "init.defaultBranch")):
        return d, False
    for n in DEFAULT_BRANCH_CANDIDATES:
        if _has_branch(repo, n):
            return n, False
    if found := _current_branch_guess(repo, cfg):
        return found, False
    return DEFAULT_BRANCH_CANDIDATES[-1], True


def release_branch(repo, cfg) -> str:
    """-> the release branch of REPO (see release_guess)."""
    return release_guess(repo, cfg)[0]


GIT_STATE_NAMES = (
    "packed-refs",
    "refs/heads",
    "refs/remotes/origin/HEAD",
    "config",
)  # files under the common git dir that release_guess reads (HEAD sits in the git dir, see _git_state_sig)

GIT_DIRS_CACHE: dict[str, tuple[str, str]] = {}  # abs repo path -> (git dir, common git dir) from `rev-parse`, ("", "") outside a repo; see clear_cache()
GIT_DETECTED_CACHE: dict[str, tuple[tuple, str]] = {}  # abs repo path -> (signature, release branch); see detected_release_branch()


def in_git(folder) -> bool:
    """True when FOLDER is in a git checkout: it, or a folder above it, holds `.git`. No git call."""
    here = os.path.abspath(folder)
    while not os.path.exists(os.path.join(here, ".git")):
        if os.path.dirname(here) == here:
            return False
        here = os.path.dirname(here)
    return True


def git_dirs(repo):
    """-> (git dir, common git dir) of REPO, resolved by one `git rev-parse` per path (worktrees and .git files included)."""
    key = os.path.abspath(repo)
    if key not in GIT_DIRS_CACHE:
        lines = _git_out(key, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir").splitlines()
        GIT_DIRS_CACHE[key] = (lines[0], lines[1]) if len(lines) == GIT_DIR_FIELDS else ("", "")
    return GIT_DIRS_CACHE[key]


def _stat_sig(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _git_state_sig(repo):
    """-> the (inode, mtime_ns, size) of every file git reads for the release branch: HEAD (git dir), packed-refs, refs/heads, refs/remotes/origin/HEAD and config (common dir). None when REPO is no repo."""
    gd, cd = git_dirs(repo)
    if not gd:
        return None
    return tuple(_stat_sig(p) for p in (os.path.join(gd, "HEAD"), *(os.path.join(cd, n) for n in GIT_STATE_NAMES)))


def detected_release_branch(repo, cfg) -> str:
    """-> release_branch(REPO, cfg), memoized per process on the git state signature (see _git_state_sig) and cfg `branch_work`: a repo HEAD or branch change shows at once, git is not spawned again while nothing changed."""
    key = os.path.abspath(repo)
    sig = (cfg.get("branch_work"), _git_state_sig(key))
    hit = GIT_DETECTED_CACHE.get(key)
    if hit and hit[0] == sig:
        return hit[1]
    branch = release_branch(key, cfg)
    GIT_DETECTED_CACHE[key] = (sig, branch)
    return branch


def _is_pipeline_branch(cfg, name):
    """-> True when NAME looks like a stage work branch (cfg `branch_work` with `*` for the feature) or a `job/` branch."""
    tpl = cfg.get("branch_work") or PROJECT_DEFAULTS["branch_work"]
    return name.startswith(JOB_BRANCH_PREFIX) or fnmatch.fnmatchcase(name, tpl.replace("{feature}", "*"))


def work_branch(cfg, name) -> str:
    """-> the work branch for feature or stage `name`: cfg `branch_work` with `{feature}` filled in (a stage `<feature>/phases/<dir>` counts as its feature). A value without `{feature}` is returned unchanged."""
    tpl = cfg.get("branch_work") or PROJECT_DEFAULTS["branch_work"]
    return tpl.replace("{feature}", str(name).split("/phases/")[0])
