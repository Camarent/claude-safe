"""Job worktree merged and review state: the `.merged` marker and its job heads, is_merged, the dirty checks, the review-base marker and the job folder list. Split from worktree_merge.py."""

import json
import os
import pathlib
import re
import subprocess
import time

from . import gitx, util, worktree_base
from .configuration import (
    BLOCKED,
    DIRTY_PATHS_SHOWN,
    DONE,
    ESCALATE,
    EV_REPORT,
    FAIL,
    GIT_LONG_TIMEOUT_S,
    MERGE_TREE_MIN_GIT,
    MERGED_TASKS_LOG,
    SCRIPT,
    WORK_DIR,
    work_branch,
)
from .plan_files import paths_in
from .steps_history import history

_GIT_VERSION: list = []  # one entry once `git --version` was read in this process


def _git_version() -> tuple[int, int]:
    """-> (major, minor) of the installed git, read once per process; (0, 0) when the text does not parse."""
    if not _GIT_VERSION:
        text = gitx.try_out(os.curdir, "--version") or ""
        m = re.search(r"(\d+)\.(\d+)", text)
        _GIT_VERSION.append((int(m.group(1)), int(m.group(2))) if m else (0, 0))
    return _GIT_VERSION[0]


def _need_merge_tree() -> None:
    """RuntimeError when git is older than MERGE_TREE_MIN_GIT: `merge-tree --write-tree` would fail and every branch would read as not merged."""
    have = _git_version()
    if have != (0, 0) and have < MERGE_TREE_MIN_GIT:
        need = ".".join(map(str, MERGE_TREE_MIN_GIT))
        raise RuntimeError(f"git >= {need} needed for `git merge-tree --write-tree` (merge checks); found {'.'.join(map(str, have))}: upgrade git")


def unmerged_commits(repo, branch, want, wt="") -> str:
    """Why removing `branch` (and its worktree `wt`) would lose work: uncommitted changes, or a file the branch changed that `want` does not hold with the branch's content (squash merges leave no ancestry, so compare blobs). "" when safe."""
    if wt and os.path.isdir(wt) and dirty_tree(wt, repo, skip_link=True):
        return f"uncommitted changes in {wt}"
    if not worktree_base.git(repo, "rev-parse", "--verify", "--quiet", branch, check=False):
        return ""
    base = worktree_base.base_branch(repo, want)
    mb = worktree_base.git(repo, "merge-base", base, branch, check=False)
    if not mb:  # no common ancestor: nothing proves the branch's work is in `base`
        return f"{branch} in {repo} shares no history with {base}"
    # merging the branch into base adds nothing when base already holds its changes (squash merges leave no ancestry);
    # a later commit on base that touches the same file does not matter. A conflict counts as not merged.
    _need_merge_tree()
    try:
        r = gitx.run(repo, "merge-tree", "--write-tree", base, branch, timeout=GIT_LONG_TIMEOUT_S)
    except subprocess.TimeoutExpired as e:  # same wording as git(): say what hung and what to check
        raise RuntimeError(
            f"git merge-tree {base} {branch} in {repo} timed out after {e.timeout:.0f} s; check the repo for a half-done merge before retrying"
        ) from e
    if r.returncode == 0 and r.stdout.split()[:1] == [worktree_base.git(repo, "rev-parse", f"{base}^{{tree}}", check=False)]:
        return ""
    if r.returncode != 0 and _base_deleted_all(repo, base, branch, mb, r.stdout):
        return ""
    return f"{branch} in {repo} is not merged into {base}"


def _base_deleted_all(repo, base, branch, mb, merge_out) -> bool:
    """True when the merge conflicts only as modify/delete and every file the branch changed was in the merge base and is absent from `base`: base deleted those files on purpose, so the branch adds nothing to base."""
    conflicts = [ln for ln in merge_out.splitlines() if ln.startswith("CONFLICT (")]
    if not conflicts or any("(modify/delete)" not in ln and "(delete/modify)" not in ln for ln in conflicts):
        return False
    changed = worktree_base.git(repo, "diff", "--name-only", mb, branch, check=False).splitlines()
    base_files = set(worktree_base.git(repo, "ls-tree", "-r", "--name-only", base, check=False).splitlines())
    # a file absent from base counts as deleted by base only when the merge base held it; a file the job added is not
    mb_files = set(worktree_base.git(repo, "ls-tree", "-r", "--name-only", mb, check=False).splitlines())
    return bool(changed) and all(f not in base_files and f in mb_files for f in changed)


class BlockedError(RuntimeError):
    """The merge cannot start (dirty or wrong-branch main checkout, uncommitted job work): not a conflict, a person must look."""


def task_parts(a_dir, stage, task) -> tuple[dict, str, list[tuple[str, str, str]]]:
    """-> (cfg, branch, [(rel, main repo, job worktree)]) for the task's existing worktrees, nested first."""
    cfg, repo, root, branch = worktree_base.layout(a_dir, stage, task)
    out = []
    for rel in [*worktree_base.nested_repos(repo), ""]:
        w = os.path.join(root, rel) if rel else root
        if os.path.isdir(w) and not os.path.islink(w):  # a symlink is a link_private read-only view of the main checkout, never a job worktree
            out.append((rel, os.path.join(repo, rel) if rel else repo, w))
    return cfg, branch, out


def _untracked_skipped(ln, inner, links) -> bool:
    """True for an untracked status line that names a nested repo (or a wt.py symlink) and so does not count."""
    return ln.startswith("?? ") and (any(i.startswith(ln[3:]) for i in inner) or ln[3:].rstrip("/") in links)


def dirty_tree(path, repo, nested=None, skip_link=False) -> list[str]:
    """Changed paths in a checkout; nested worktrees/repos that sit inside it do not count. NESTED = checkouts_in(repo) when the caller has it. SKIP_LINK: PATH is a job worktree part, where a symlink is wt.py's read-only view of a private repo's main copy: no job work, and `git status` there would report the main copy's own edits as the job's. A main checkout that is itself a link is still checked."""
    if skip_link and os.path.islink(path):
        return []
    inner = [n + "/" for n in (worktree_base.checkouts_in(repo) if nested is None else nested)]
    links = {
        n for n in worktree_base.LINK if os.path.islink(os.path.join(path, n))
    }  # wt.py's own symlinks: a `node_modules/` ignore entry does not match a symlink
    status = worktree_base.git(path, "status", "--porcelain", check=False).split("\n")
    return [ln for ln in status if ln and not _untracked_skipped(ln, inner, links)]


PIPELINE_DIRS = (".work/", ".wt/", ".audits/")  # the pipeline's own folders: never a stray edit


def _plan_paths(a_dir, stage) -> set[str] | None:
    """-> the paths named by the stage's plan .md files and job manifest, or None when the plan folder cannot be listed."""
    plan = os.path.join(os.path.abspath(a_dir), WORK_DIR, stage)
    try:
        files = [os.path.join(plan, f) for f in os.listdir(plan) if f.endswith(".md")]
    except OSError:
        return None
    named = {p for f in files for p in paths_in(pathlib.Path(f).read_text(encoding="utf-8", errors="replace"))}
    named |= {rel for job in worktree_base.read_manifest(a_dir, stage).values() for rel in job.get("repos", {})}
    return named


def _names_repo(named, rel) -> bool:
    """True when a named path is the nested repo REL or lies inside it."""
    return any(p == rel or p.startswith(rel + "/") for p in named)


def touched_nested(a_dir, stage, nested) -> list[str]:
    """-> the nested repos of NESTED that STAGE touches (a Predicted path of its task files or a job manifest repo lies inside), or NESTED whole when the stage has no plan yet."""
    named = _plan_paths(a_dir, stage)
    if not named:
        return nested
    return [n for n in nested if _names_repo(named, n)]


def dirty_report(a_dir, stage=None) -> str:
    """ "" when the main checkout and every nested repo hold no uncommitted work, else one line naming the files.
    Run before a pipeline starts: a hung or hand-run agent may have left edits.
    With STAGE, a nested repo the stage's plan does not touch is not checked."""
    out = []
    inside = worktree_base.checkouts_in(a_dir)
    nested = [n for n in inside if not worktree_base.is_own_worktree(a_dir, n)]
    for rel in ["", *(touched_nested(a_dir, stage, nested) if stage else nested)]:
        r = os.path.join(a_dir, rel) if rel else a_dir
        out += [
            f"{rel + ': ' if rel else ''}{ln.strip()}"
            for ln in dirty_tree(r, r, None if rel else inside)
            if not any(ln[3:].startswith(p) for p in PIPELINE_DIRS)
        ]
    if not out:
        return ""
    shown = ", ".join(out[:DIRTY_PATHS_SHOWN]) + (f", +{len(out) - DIRTY_PATHS_SHOWN} more" if len(out) > DIRTY_PATHS_SHOWN else "")
    return f"blocked: uncommitted changes in {a_dir}: {shown}. Commit or drop them (a hung agent may have left them), or rerun with --allow-dirty"


MERGED_MARKER = ".merged"


MERGED_MIN_SHA = 7  # shortest abbreviated sha a marker head may have and still be compared by prefix


MERGED_LEGACY = "1"  # marker text of an older mark_merged: no job branch heads recorded, so it cannot be checked


def _job_heads(a_dir, stage, task) -> dict[str, str]:
    """-> {repo rel ("." for the main repo): full head sha of the job branch} for the task's worktrees (a short sha can grow as the repo gains objects, so the same commit would compare unequal)."""
    _cfg, branch, parts = task_parts(a_dir, stage, task)
    return {rel or ".": worktree_base.git(r, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}", check=False) for rel, r, _w in parts}


def _same_head(recorded, now) -> bool:
    """True when two shas name the same commit although one may be abbreviated (markers written before the full sha was stored)."""
    return isinstance(recorded, str) and len(recorded) >= MERGED_MIN_SHA and bool(now) and (now.startswith(recorded) or recorded.startswith(now))


def marker_state(a_dir, stage, task) -> str:
    """-> "none" (no marker), "valid" (the marker's job branch heads are unchanged, or it is an older marker without heads) or "stale" (a head moved, the marker is unreadable or no worktree is left to compare)."""
    path = os.path.join(os.path.dirname(worktree_base.layout(a_dir, stage, task)[2]), MERGED_MARKER)
    if not os.path.isfile(path):
        return "none"
    text = util.read_text(path).strip()
    if text == MERGED_LEGACY:
        return "valid"
    try:
        recorded = json.loads(text)
    except ValueError:  # a torn or hand-edited marker proves nothing
        return "stale"
    heads = _job_heads(a_dir, stage, task)
    same = isinstance(recorded, dict) and set(recorded) == set(heads) and all(_same_head(recorded[k], heads[k]) for k in heads)
    return "valid" if heads and same else "stale"


def dev_done_last(log: list[dict], task: str) -> bool:
    """True when the task's events since its last retry hold a DONE report by a dev or reviewer (not a script) and no FAIL, BLOCKED or ESCALATE report (script reports included) after it. The job of an empty task is settled only by this."""
    reports = [e for e in history(log, task) if e.get("ev") == EV_REPORT]
    last_done = max((i for i, e in enumerate(reports) if e.get("verdict") == DONE and e.get("role") != SCRIPT), default=-1)
    return last_done >= 0 and not any(e.get("verdict") in (FAIL, BLOCKED, ESCALATE) for e in reports[last_done + 1 :])


def marked_merged(a_dir, stage, task) -> bool:
    """True while the task's `.merged` marker is valid (`marker_state`): it records the job branch head of every repo and counts only while each head is unchanged, so a rework commit made after a hand merge is merged and guarded again. Mark a hand merge last, right before the branch and worktree are removed."""
    return marker_state(a_dir, stage, task) == "valid"


def mark_merged(a_dir, stage, task) -> dict:
    """The task's work was merged by hand (a conflict fix): later `merge` skips it and `remove` stops guarding it, while the job branches keep the heads they have now (`marked_merged`)."""
    base = os.path.dirname(worktree_base.layout(a_dir, stage, task)[2])
    os.makedirs(base, exist_ok=True)
    util.write_text(os.path.join(base, MERGED_MARKER), json.dumps(_job_heads(a_dir, stage, task), sort_keys=True) + "\n")
    return {"marked": task}


def job_tip(r, branch, w) -> str:
    """The commit that holds one job part's work: its branch, or, once the branch is gone (deleted by hand), the job worktree's HEAD. "" when neither exists."""
    if worktree_base.git(r, "rev-parse", "--verify", "--quiet", branch, check=False):
        return branch
    return worktree_base.git(w, "rev-parse", "--verify", "--quiet", "HEAD", check=False)


def merged_log(a_dir, stage) -> pathlib.Path:
    return pathlib.Path(a_dir, WORK_DIR, stage, MERGED_TASKS_LOG)


def recorded_merged(a_dir, stage) -> list[str]:
    """The tasks recorded as merged into the stage branch by earlier calls, in order. No record yet: []. An unreadable record raises RuntimeError."""
    p = merged_log(a_dir, stage)
    if not p.is_file():
        return []
    try:
        recorded = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise RuntimeError(f"merged-task record {p} unreadable ({e}): restore it or remove it") from e
    if not (isinstance(recorded, list) and all(isinstance(t, str) for t in recorded)):
        raise RuntimeError(f"merged-task record {p} unreadable (not a list of task names): restore it or remove it")
    return recorded


def is_merged(a_dir, stage, task) -> bool:
    """True when every job part's work (`job_tip`: its branch, or the worktree HEAD once the branch is gone) is already in the work branch (merge-tree check, uncommitted changes count as not merged). A `.merged` marker alone proves nothing (it may be stale). False when it cannot tell (no worktree, no commit)."""
    cfg, branch, parts = task_parts(a_dir, stage, task)
    want = work_branch(cfg, stage)
    for _rel, r, w in parts:
        tip = job_tip(r, branch, w)
        if not tip or unmerged_commits(r, tip, want, w):
            return False
    return bool(parts)


def review_marker(a_dir, stage, task) -> str:
    """The review-base marker lives next to the job folder, outside every repo root, so it never shows as dirty."""
    return os.path.join(os.path.abspath(a_dir), ".wt", stage, f"{task}.review-base")


def review_begin(a_dir, stage, task) -> dict:
    """Before the reviewer edits for mutation checks: record the HEAD of each job worktree. Blocked (RuntimeError naming the files) when one is dirty or there is none."""
    _cfg, _branch, parts = task_parts(a_dir, stage, task)
    if not parts:
        raise RuntimeError(f"task {task} has no job worktree to review")
    marker = review_marker(a_dir, stage, task)
    if os.path.isfile(marker):  # an earlier run died before its reset: put that state back first, then check
        review_reset(a_dir, stage, task)
    dirty = [f"{rel + ': ' if rel else ''}{ln.strip()}" for rel, r, w in parts for ln in dirty_tree(w, r)]
    if dirty:
        raise BlockedError(
            f"job worktree of {task} has uncommitted changes, the reviewer would not be able to reset it: {', '.join(dirty[:DIRTY_PATHS_SHOWN])}"
        )
    shas = {rel: worktree_base.git(w, "rev-parse", "HEAD") for rel, _r, w in parts}
    pathlib.Path(marker).write_text(json.dumps({"shas": shas, "time": time.time()}), encoding="utf-8")
    return {"shas": shas}


def review_reset(a_dir, stage, task) -> dict:
    """Undo whatever the reviewer did in the job worktrees: reset --hard to the recorded HEAD, clean -fd (no -x: ignored build/seed files stay), verify.
    RuntimeError when HEAD or the status is still wrong (the marker stays). No marker = nothing to do. Idempotent."""
    marker = review_marker(a_dir, stage, task)
    if not os.path.isfile(marker):
        return {"reset": False}
    try:
        shas = json.loads(pathlib.Path(marker).read_text(encoding="utf-8"))["shas"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise RuntimeError(f"review marker {marker} is unreadable ({e}); reset the job worktree by hand") from e
    _cfg, _branch, parts = task_parts(a_dir, stage, task)
    for rel, r, w in parts:
        sha = shas.get(rel)
        if not sha:
            continue
        worktree_base.git(w, "reset", "--hard", "-q", sha)
        worktree_base.git(w, "clean", "-fdq", *[f"--exclude=/{n}" for n in worktree_base.LINK])  # the symlinks create() made stay
        head, left = worktree_base.git(w, "rev-parse", "HEAD", check=False), dirty_tree(w, r)
        if head != sha or left:
            raise RuntimeError(
                f"review reset of {w} failed: HEAD {head[:9] or '?'} (want {sha[:9]}), left: {', '.join(x.strip() for x in left[:8]) or 'nothing'}"
            )
    os.remove(marker)
    return {"reset": True}


def review_pending(a_dir, stage) -> list[str]:
    """Tasks of a stage whose review marker is still there (the reviewer or the driver died before the reset)."""
    base = os.path.join(os.path.abspath(a_dir), ".wt", stage)
    return sorted(f[: -len(".review-base")] for f in os.listdir(base) if f.endswith(".review-base")) if os.path.isdir(base) else []


def list_wt(a_dir, stage) -> list[str]:
    base = os.path.join(os.path.abspath(a_dir), ".wt", stage)
    return sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))) if os.path.isdir(base) else []
