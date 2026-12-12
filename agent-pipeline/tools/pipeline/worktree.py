"""Job worktrees: create, commit, merge, remove, review markers. The command line is wt.py."""

import os
import pathlib
import re

from . import gitx, util
from .configuration import (
    WORK_DIR,
    work_branch,
)
from .plan_files import paths_in
from .worktree_base import (
    LINK as LINK,
)
from .worktree_base import (
    SKIP as SKIP,
)
from .worktree_base import (
    _add as _add,
)
from .worktree_base import (
    _base_branch as _base_branch,
)
from .worktree_base import (
    _catch_up as _catch_up,
)
from .worktree_base import (
    _exclude_link as _exclude_link,
)
from .worktree_base import (
    _job_worktrees as _job_worktrees,
)
from .worktree_base import (
    _looks_like_repo as _looks_like_repo,
)
from .worktree_base import (
    _manifest as _manifest,
)
from .worktree_base import (
    _manifest_lock as _manifest_lock,
)
from .worktree_base import (
    _stray_ignored as _stray_ignored,
)
from .worktree_base import (
    _unique_branch as _unique_branch,
)
from .worktree_base import (
    _write_manifest as _write_manifest,
)
from .worktree_base import (
    git as git,
)
from .worktree_base import (
    layout as layout,
)
from .worktree_base import (
    live_job as live_job,
)
from .worktree_base import (
    nested_repo_of as nested_repo_of,
)
from .worktree_base import (
    nested_repos as nested_repos,
)
from .worktree_base import (
    read_manifest as read_manifest,
)
from .worktree_merge import (
    _GIT_VERSION as _GIT_VERSION,
)
from .worktree_merge import (
    CONFLICT_HUNK_CHARS as CONFLICT_HUNK_CHARS,
)
from .worktree_merge import (
    MERGED_LEGACY as MERGED_LEGACY,
)
from .worktree_merge import (
    MERGED_MARKER as MERGED_MARKER,
)
from .worktree_merge import (
    MERGED_MIN_SHA as MERGED_MIN_SHA,
)
from .worktree_merge import (
    PATCH_CAP as PATCH_CAP,
)
from .worktree_merge import (
    PIPELINE_DIRS as PIPELINE_DIRS,
)
from .worktree_merge import (
    SUBJECT as SUBJECT,
)
from .worktree_merge import (
    Blocked as Blocked,
)
from .worktree_merge import (
    Conflict as Conflict,
)
from .worktree_merge import (
    _abs_tails as _abs_tails,
)
from .worktree_merge import (
    _apply_modes as _apply_modes,
)
from .worktree_merge import (
    _check_merge_preconditions as _check_merge_preconditions,
)
from .worktree_merge import (
    _commit_squash as _commit_squash,
)
from .worktree_merge import (
    _conflict_hunks as _conflict_hunks,
)
from .worktree_merge import (
    _dirty as _dirty,
)
from .worktree_merge import (
    _driver_holder as _driver_holder,
)
from .worktree_merge import (
    _git_version as _git_version,
)
from .worktree_merge import (
    _job_heads as _job_heads,
)
from .worktree_merge import (
    _log_forced as _log_forced,
)
from .worktree_merge import (
    _need_merge_tree as _need_merge_tree,
)
from .worktree_merge import (
    _parts as _parts,
)
from .worktree_merge import (
    _predicted as _predicted,
)
from .worktree_merge import (
    _record_scope as _record_scope,
)
from .worktree_merge import (
    _refuse_unmerged_removal as _refuse_unmerged_removal,
)
from .worktree_merge import (
    _remove_state_files as _remove_state_files,
)
from .worktree_merge import (
    _remove_worktrees as _remove_worktrees,
)
from .worktree_merge import (
    _same_head as _same_head,
)
from .worktree_merge import (
    _save_patch as _save_patch,
)
from .worktree_merge import (
    _unmerged as _unmerged,
)
from .worktree_merge import (
    clean as clean,
)
from .worktree_merge import (
    commit as commit,
)
from .worktree_merge import (
    diff as diff,
)
from .worktree_merge import (
    dirty_report as dirty_report,
)
from .worktree_merge import (
    empty_job as empty_job,
)
from .worktree_merge import (
    is_merged as is_merged,
)
from .worktree_merge import (
    list_wt as list_wt,
)
from .worktree_merge import (
    mark_merged as mark_merged,
)
from .worktree_merge import (
    marked_merged as marked_merged,
)
from .worktree_merge import (
    marker_state as marker_state,
)
from .worktree_merge import (
    merge as merge,
)
from .worktree_merge import (
    remove as remove,
)
from .worktree_merge import (
    review_begin as review_begin,
)
from .worktree_merge import (
    review_marker as review_marker,
)
from .worktree_merge import (
    review_pending as review_pending,
)
from .worktree_merge import (
    review_reset as review_reset,
)
from .worktree_merge import (
    settled_job as settled_job,
)
from .worktree_merge import (
    skip_blocker as skip_blocker,
)
from .worktree_merge import (
    subject_ok as subject_ok,
)
from .worktree_merge import (
    touched_nested as touched_nested,
)
from .worktree_refresh import (
    RefreshConflict as RefreshConflict,
)
from .worktree_refresh import (
    _abort_rebase as _abort_rebase,
)
from .worktree_refresh import (
    _is_doc_path as _is_doc_path,
)
from .worktree_refresh import (
    _own_commits as _own_commits,
)
from .worktree_refresh import (
    _rebase_job as _rebase_job,
)
from .worktree_refresh import (
    _rebase_state as _rebase_state,
)
from .worktree_refresh import (
    _skip_dirty as _skip_dirty,
)
from .worktree_refresh import (
    dirty_tracked as dirty_tracked,
)
from .worktree_refresh import (
    pick_commits as pick_commits,
)
from .worktree_refresh import (
    refresh as refresh,
)
from .worktree_refresh import (
    refresh_stale as refresh_stale,
)
from .worktree_setup import (
    _copy_mtimes as _copy_mtimes,
)
from .worktree_setup import (
    _requirement_steps as _requirement_steps,
)
from .worktree_setup import (
    _run_setup as _run_setup,
)
from .worktree_setup import (
    _seed_build as _seed_build,
)
from .worktree_setup import (
    _seed_index as _seed_index,
)
from .worktree_setup import (
    repair_env as repair_env,
)


def link_private(repo, root, prefix, skip=(), nested=None) -> list:
    """Symlink every nested repo below PREFIX (pipeline.json `nested_repo_dir_prefix`; "" = off) that ROOT has no worktree of (SKIP = their relative paths) to the main checkout's copy, so a dev or an acceptance command can read a gitignored private repo. NESTED = the nested repos of REPO when the caller has them already. -> the links made. A link stays only when git ignores it in ROOT (`check-ignore`): otherwise it would show as an untracked path, make the worktree dirty and could be committed, so it is removed again (any project). A write through a link reaches the main checkout: tasks that edit a nested repo must name its files (they get a worktree of their own)."""
    made = []
    for rel in (nested_repos(repo) if nested is None else nested) if prefix else []:
        dst = os.path.join(root, rel)
        if rel.startswith(prefix) and rel not in skip and not os.path.lexists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.symlink(os.path.join(repo, rel), dst)
            if gitx.run(root, "check-ignore", "-q", rel).returncode == 0:
                made.append(dst)
            else:
                os.remove(dst)
    return made


def _check_named_dirs(a_dir, stage, task, repo, root, text, fresh, prefix):
    """Stop when the task names a PREFIX<dir> nested repo (pipeline.json `nested_repo_dir_prefix`; "" = off) that no worktree covers: the dev would edit the main checkout. Named only in Done/Test text does not count (data, an export)."""
    if not prefix:
        return
    for m in re.finditer(r"(?<![\w.-])" + re.escape(prefix) + r"([\w.-]+)", text):
        rel = prefix + m.group(1)
        if not any(p == rel or p.startswith(rel + "/") for p in paths_in(text)):
            continue  # named only in Done/Test text: not a repo the dev must work in, nothing to hold
        if os.path.exists(os.path.join(repo, rel)) and not os.path.exists(os.path.join(root, rel)):
            if fresh:  # leave nothing half-made behind; a reused worktree may hold the dev's commits, so keep it
                remove(a_dir, stage, task, force=True)
            raise RuntimeError(f"task {task} names {rel}, but it has no git repo, so no job worktree can hold it: `git init` it (local dev branch) and retry")


def _put_entry(a_dir, stage, task, info):
    with _manifest_lock(a_dir, stage):
        m = read_manifest(a_dir, stage)
        m[task] = info
        _write_manifest(a_dir, stage, m)


def _early_entry(a_dir, stage, task, info):
    """Write the task's first manifest entry before the worktree is added: a crash later in `create` still leaves a worktree `live_job` sees (create rewrites the entry with every repo at its end). A task already in the manifest keeps its entry. -> True when this call made the entry."""
    with _manifest_lock(a_dir, stage):
        m = read_manifest(a_dir, stage)
        if task in m:
            return False
        m[task] = info
        _write_manifest(a_dir, stage, m)
        return True


def _drop_entry(a_dir, stage, task):
    """Remove the task's manifest entry (the worktree could not be added, so no stale entry stays for readers of the manifest)."""
    with _manifest_lock(a_dir, stage):
        m = read_manifest(a_dir, stage)
        if m.pop(task, None) is not None:
            _write_manifest(a_dir, stage, m)


def _add_with_entry(a_dir, stage, task, spec):
    """Write the early manifest entry, then add the main worktree (SPEC = repo, root, branch, want). When the add fails and this call made the entry, the entry goes again: no stale entry stays for readers of the manifest."""
    repo, root, branch, want = spec
    early = _early_entry(a_dir, stage, task, {"branch": branch, "root": root, "base": want, "repos": {os.path.basename(repo): root}})
    try:
        _add(repo, root, branch, want)
    except BaseException:
        if early and not os.path.isdir(root):
            _drop_entry(a_dir, stage, task)
        raise


def _add_nested(repo, root, rel, branch, want):
    """Give the job worktree ROOT a real worktree of the nested repo REL (a link_private view of it is replaced; the link comes back when the worktree cannot be added). -> its path."""
    sub = os.path.join(root, rel)
    target = (
        os.readlink(sub) if os.path.islink(sub) else ""
    )  # a link_private view from an earlier create: the task now names this repo, so it gets a real worktree
    if target:
        os.remove(sub)
    fresh_sub = not os.path.isdir(sub)
    try:
        _add(os.path.join(repo, rel), sub, branch, want)
    except BaseException:
        if target and not os.path.lexists(sub):
            os.symlink(target, sub)
        raise
    if fresh_sub:
        _seed_index(os.path.join(repo, rel), sub)
        _copy_mtimes(os.path.join(repo, rel), sub)
    return sub


def add_repo(a_dir, stage, task, rel) -> dict:
    """A dev needs a nested repo its task does not list: give the task's job worktree a real worktree of REL (on the job branch) and record it, so commit, review and merge handle it like a listed repo. -> the manifest entry."""
    cfg, repo, root, branch = layout(a_dir, stage, task)
    if rel not in nested_repos(repo):
        raise Blocked(f"{rel} is not a nested git repo of {repo} (known: {', '.join(nested_repos(repo)) or 'none'})")
    with _manifest_lock(a_dir, stage):
        m = read_manifest(a_dir, stage)
        if task not in m or not os.path.isdir(m[task]["root"]):
            raise Blocked(f"task {task} has no job worktree in stage {stage}")
        m[task]["repos"][rel] = _add_nested(repo, root, rel, branch, work_branch(cfg, stage))
        _write_manifest(a_dir, stage, m)
    return m[task]


def _wants_nested(a_dir, stage, task, root, rel, text):
    """True when the task's job worktree ROOT gets a real worktree of the nested repo REL: its brief TEXT names it, or `wt.py add-repo` added it earlier (the manifest and the folder say so)."""
    sub = os.path.join(root, rel)
    added = os.path.isdir(sub) and not os.path.islink(sub) and rel in (read_manifest(a_dir, stage).get(task) or {}).get("repos", {})
    return added or bool(re.search(r"(?<![\w.-])" + re.escape(rel) + r"(?![\w-])", text))  # named by the task, or added later


def create(a_dir, stage, task) -> dict:
    cfg, repo, root, branch = layout(a_dir, stage, task)
    want = work_branch(cfg, stage)
    nested = nested_repos(repo)
    state = os.path.join(os.path.dirname(root), ".branch")
    if not os.path.isfile(state):  # first call for this task: pick a free name and keep it for every later call (rework, review, merge, remove)
        branch = _claim_branch(repo, stage, task, nested, state)
    fresh = not os.path.isdir(root)
    _add_with_entry(a_dir, stage, task, (repo, root, branch, want))
    if fresh:
        _seed_fresh(a_dir, stage, task, repo, root, cfg)
    _link_shared(repo, root)
    text = ""
    tf = os.path.join(a_dir, WORK_DIR, stage, f"{task}.md")
    if os.path.isfile(tf):
        text = pathlib.Path(tf).read_text(encoding="utf-8")
    repos = {os.path.basename(repo): root}
    for rel in nested:
        if _wants_nested(a_dir, stage, task, root, rel, text):
            repos[rel] = _add_nested(repo, root, rel, branch, want)
    prefix = cfg.get("nested_repo_dir_prefix") or ""
    _check_named_dirs(a_dir, stage, task, repo, root, text, fresh, prefix)
    link_private(repo, root, prefix, repos, nested)
    info = {"branch": branch, "root": root, "base": want, "repos": repos}
    _put_entry(a_dir, stage, task, info)
    return info


def _claim_branch(repo, stage, task, nested, state) -> str:
    """Pick a free branch name for the task and write it to the `state` file (kept for every later call)."""
    branch = _unique_branch(repo, stage, task, nested)
    os.makedirs(os.path.dirname(state), exist_ok=True)
    util.write_text(state, branch + "\n")
    return branch


def _seed_fresh(a_dir, stage, task, repo, root, cfg) -> None:
    """First-time seeding of a new job worktree: index, build files, mtimes, setup command."""
    _seed_index(repo, root)
    _seed_build(repo, root, cfg.get("seed_build") or [])
    _copy_mtimes(repo, root)
    _run_setup(a_dir, stage, task, root, cfg)


def _link_shared(repo, root) -> None:
    """Symlink the LINK entries of the repo into the job worktree and exclude the links from git."""
    for name in LINK:
        src, dst = os.path.join(repo, name), os.path.join(root, name)
        if os.path.isdir(src) and not os.path.lexists(dst):
            os.symlink(src, dst)
        if os.path.islink(dst):
            _exclude_link(root, name)
