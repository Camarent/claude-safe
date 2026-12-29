"""Job worktrees: create, commit, merge, remove, review markers. The command line is wt.py."""

import os
import pathlib
import re

from . import gitx, util, worktree_base, worktree_marks, worktree_merge, worktree_setup
from .configuration import (
    WORK_DIR,
    work_branch,
)
from .plan_files import paths_in


def link_private(repo, root, prefix, skip=(), nested=None) -> list:
    """Symlink every nested repo below PREFIX (pipeline.json `nested_repo_dir_prefix`; "" = off) that ROOT has no worktree of (SKIP = their relative paths) to the main checkout's copy, so a dev or an acceptance command can read a gitignored private repo. NESTED = the nested repos of REPO when the caller has them already. -> the links made. A link stays only when git ignores it in ROOT (`check-ignore`): otherwise it would show as an untracked path, make the worktree dirty and could be committed, so it is removed again (any project). A write through a link reaches the main checkout: tasks that edit a nested repo must name its files (they get a worktree of their own)."""
    made = []
    for rel in (worktree_base.nested_repos(repo) if nested is None else nested) if prefix else []:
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
                worktree_merge.remove(a_dir, stage, task, force=True)
            raise RuntimeError(f"task {task} names {rel}, but it has no git repo, so no job worktree can hold it: `git init` it (local dev branch) and retry")


def _put_entry(a_dir, stage, task, info):
    with worktree_base.manifest_lock(a_dir, stage):
        m = worktree_base.read_manifest(a_dir, stage)
        m[task] = info
        worktree_base.write_manifest(a_dir, stage, m)


def _early_entry(a_dir, stage, task, info):
    """Write the task's first manifest entry before the worktree is added: a crash later in `create` still leaves a worktree `live_job` sees (create rewrites the entry with every repo at its end). A task already in the manifest keeps its entry. -> True when this call made the entry."""
    with worktree_base.manifest_lock(a_dir, stage):
        m = worktree_base.read_manifest(a_dir, stage)
        if task in m:
            return False
        m[task] = info
        worktree_base.write_manifest(a_dir, stage, m)
        return True


def _drop_entry(a_dir, stage, task):
    """Remove the task's manifest entry (the worktree could not be added, so no stale entry stays for readers of the manifest)."""
    with worktree_base.manifest_lock(a_dir, stage):
        m = worktree_base.read_manifest(a_dir, stage)
        if m.pop(task, None) is not None:
            worktree_base.write_manifest(a_dir, stage, m)


def _add_with_entry(a_dir, stage, task, spec):
    """Write the early manifest entry, then add the main worktree (SPEC = repo, root, branch, want). When the add fails and this call made the entry, the entry goes again: no stale entry stays for readers of the manifest."""
    repo, root, branch, want = spec
    early = _early_entry(a_dir, stage, task, {"branch": branch, "root": root, "base": want, "repos": {os.path.basename(repo): root}})
    try:
        worktree_base.add(repo, root, branch, want)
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
        worktree_base.add(os.path.join(repo, rel), sub, branch, want)
    except BaseException:
        if target and not os.path.lexists(sub):
            os.symlink(target, sub)
        raise
    if fresh_sub:
        worktree_setup.seed_index(os.path.join(repo, rel), sub)
        worktree_setup.copy_mtimes(os.path.join(repo, rel), sub)
    return sub


def add_repo(a_dir, stage, task, rel) -> dict:
    """A dev needs a nested repo its task does not list: give the task's job worktree a real worktree of REL (on the job branch) and record it, so commit, review and merge handle it like a listed repo. -> the manifest entry."""
    cfg, repo, root, branch = worktree_base.layout(a_dir, stage, task)
    if rel not in worktree_base.nested_repos(repo):
        raise worktree_marks.BlockedError(f"{rel} is not a nested git repo of {repo} (known: {', '.join(worktree_base.nested_repos(repo)) or 'none'})")
    with worktree_base.manifest_lock(a_dir, stage):
        m = worktree_base.read_manifest(a_dir, stage)
        if task not in m or not os.path.isdir(m[task]["root"]):
            raise worktree_marks.BlockedError(f"task {task} has no job worktree in stage {stage}")
        m[task]["repos"][rel] = _add_nested(repo, root, rel, branch, work_branch(cfg, stage))
        worktree_base.write_manifest(a_dir, stage, m)
    return m[task]


def _wants_nested(a_dir, stage, task, root, rel, text):
    """True when the task's job worktree ROOT gets a real worktree of the nested repo REL: its brief TEXT names it, or `wt.py add-repo` added it earlier (the manifest and the folder say so)."""
    sub = os.path.join(root, rel)
    added = os.path.isdir(sub) and not os.path.islink(sub) and rel in (worktree_base.read_manifest(a_dir, stage).get(task) or {}).get("repos", {})
    return added or bool(re.search(r"(?<![\w.-])" + re.escape(rel) + r"(?![\w-])", text))  # named by the task, or added later


def create(a_dir, stage, task) -> dict:
    cfg, repo, root, branch = worktree_base.layout(a_dir, stage, task)
    want = work_branch(cfg, stage)
    nested = worktree_base.nested_repos(repo)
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
    branch = worktree_base.unique_branch(repo, stage, task, nested)
    os.makedirs(os.path.dirname(state), exist_ok=True)
    util.write_text(state, branch + "\n")
    return branch


def _seed_fresh(a_dir, stage, task, repo, root, cfg) -> None:
    """First-time seeding of a new job worktree: index, build files, mtimes, setup command."""
    worktree_setup.seed_index(repo, root)
    worktree_setup.seed_build_files(repo, root, cfg.get("seed_build") or [])
    worktree_setup.copy_mtimes(repo, root)
    worktree_setup.run_setup(a_dir, stage, task, root, cfg)


def _link_shared(repo, root) -> None:
    """Symlink the LINK entries of the repo into the job worktree and exclude the links from git."""
    for name in worktree_base.LINK:
        src, dst = os.path.join(repo, name), os.path.join(root, name)
        if os.path.isdir(src) and not os.path.lexists(dst):
            os.symlink(src, dst)
        if os.path.islink(dst):
            worktree_base.exclude_link(root, name)
