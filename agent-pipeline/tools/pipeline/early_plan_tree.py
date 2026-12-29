"""Code tree at a fixed commit for the early planner: a detached git worktree of REPO at COMMIT, so the planner reads the code
the planned phase starts from, not the code the running phase changes.

The context manager yields the session cwd. When REPO is the workspace itself, the cwd is the tree. When REPO is a subfolder of
WORKSPACE, the cwd is a scratch folder: the tree sits under the repo's name and every other workspace entry is a link to the real one.
In both layouts the tree's WORK_DIR links to the workspace's WORK_DIR, so task files land in the real work folder.

Every exit removes the links, the tree (git worktree remove and prune) and the scratch folder. A link is only unlinked, never followed,
so its target is never deleted."""

import os
import tempfile
from collections.abc import Generator
from contextlib import contextmanager

from . import gitx
from .configuration import EARLY_PLAN_TREE_DIR, EARLY_PLAN_TREE_TMP_PREFIX, LOCAL_CONFIG_FILE, PROJECT_FILE, WORK_DIR

# per-machine settings files a git tree at a commit does not hold: linked from the workspace so the planner reads the same overrides
SETTINGS_FILES = (LOCAL_CONFIG_FILE, PROJECT_FILE)


def _link(target, path, links) -> None:
    """Symlink PATH to TARGET and record PATH in LINKS, so the caller can unlink it on exit."""
    os.symlink(target, path)
    links.append(path)


def _link_entries(workspace, scratch, skip, links) -> None:
    """Link every entry of WORKSPACE into SCRATCH except the entry SKIP (the repo's own folder, which holds the tree)."""
    for name in os.listdir(workspace):
        if name != skip:
            _link(os.path.join(workspace, name), os.path.join(scratch, name), links)


def _link_settings(workspace, cwd, links) -> None:
    """Link each SETTINGS_FILES entry of WORKSPACE that exists into CWD, unless CWD already holds that name (a tracked file, or a link
    from _link_entries)."""
    for name in SETTINGS_FILES:
        source = os.path.join(workspace, name)
        target = os.path.join(cwd, name)
        if os.path.isfile(source) and not os.path.lexists(target):
            _link(source, target, links)


@contextmanager
def early_plan_tree(repo, commit, workspace=None) -> Generator[str]:
    """Yield the session cwd of the early planner: a detached worktree of REPO at COMMIT, inside a scratch folder when REPO is a
    subfolder of WORKSPACE (default: REPO). Raises RuntimeError when git cannot make the worktree; the tree and the scratch folder
    are removed on every exit, error included."""
    workspace = workspace or repo
    rel = os.path.relpath(os.path.realpath(repo), os.path.realpath(workspace))
    if rel == os.pardir or rel.startswith(os.pardir + os.sep):
        raise ValueError(f"early plan tree: repo {repo} is not inside the workspace {workspace}")
    subfolder = rel != os.curdir
    with tempfile.TemporaryDirectory(prefix=EARLY_PLAN_TREE_TMP_PREFIX) as scratch:
        tree = os.path.join(scratch, rel) if subfolder else os.path.join(scratch, EARLY_PLAN_TREE_DIR)
        links: list[str] = []
        try:
            if subfolder:
                _link_entries(workspace, scratch, rel.split(os.sep, 1)[0], links)
            os.makedirs(os.path.dirname(tree), exist_ok=True)
            added = gitx.run(repo, "worktree", "add", "--detach", tree, commit)
            if added.returncode:
                raise RuntimeError(f"early plan tree: git worktree add {commit} failed: {added.stderr.strip()}")
            work_target = os.path.join(workspace, WORK_DIR)
            os.makedirs(work_target, exist_ok=True)
            _link(work_target, os.path.join(tree, WORK_DIR), links)
            cwd = scratch if subfolder else tree
            _link_settings(workspace, cwd, links)
            yield cwd
        finally:
            for link in reversed(links):
                os.unlink(link)
            gitx.run(repo, "worktree", "remove", "--force", tree)
            gitx.run(repo, "worktree", "prune")
