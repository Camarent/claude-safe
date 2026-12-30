"""Autofix of a job's changed files before its commit: the project's `dev_fix_cmd` clears format and safe lint findings, so a dev session is spent
only on what a tool cannot fix."""

import os
import shlex
from collections.abc import Sequence

from . import gitx, worktree_check
from .configuration import DEV_FIX_CMD_KEY, project

FILES_FIELD = "{files}"  # the place of the changed files in dev_fix_cmd


def changed_files(worktree: str) -> list[str]:
    """-> the sorted regular files of WORKTREE that differ from HEAD: new ones included, deleted ones, ignored ones and links left out."""
    listed = [gitx.run(worktree, "diff", "--name-only", "-z", "HEAD"), gitx.run(worktree, "ls-files", "--others", "--exclude-standard", "-z")]
    names = {name for out in listed if out.returncode == 0 for name in out.stdout.split("\0") if name}
    paths = {name: os.path.join(worktree, name) for name in names}
    return sorted(name for name, path in paths.items() if os.path.isfile(path) and not os.path.islink(path))


def autofix(a_dir: str, worktree: str, nested: Sequence[str] = ()) -> str:
    """Run the `dev_fix_cmd` of the project A_DIR on the changed files of WORKTREE; nothing when it is not set or no file changed.
    NESTED: the job's nested repos, relative to WORKTREE; their changed files are in the same one run. -> "" when it exits 0, else the text for the dev. A red
    one stops nothing:
    a fixer exits red while findings remain, and the end check and the gates judge those; a broken command must still be seen."""
    cmd = project(a_dir)[DEV_FIX_CMD_KEY]
    if not cmd:
        return ""
    files = changed_files(worktree) + [os.path.join(rel, name) for rel in nested for name in changed_files(os.path.join(worktree, rel))]
    if not files:
        return ""
    passed, tail = worktree_check.run_check(cmd.replace(FILES_FIELD, shlex.join(files)), worktree)
    return "" if passed else f"wt.py commit: the autofix `{cmd}` exited red in {worktree}; the commit goes on.\n{tail}"
