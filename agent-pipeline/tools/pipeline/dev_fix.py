"""Autofix of a job's changed files before its commit: the project's `dev_fix_cmd` clears format and safe lint findings, so a dev session is spent
only on what a tool cannot fix."""

import os
import re
import shlex
from collections.abc import Sequence

from . import gitx, worktree_check
from .configuration import DEV_FIX_CMD_KEY, project

FILES_RE = re.compile(r"\{files(?::([\w,]+))?\}")  # the place of the changed files in dev_fix_cmd; `{files:go}`, `{files:ts,tsx}` take those extensions only
PART_SEP = " && "
ALL_FILES_HINT = "The command got every changed file, of any type: write `{files:<ext>,<ext>}` in `dev_fix_cmd` to give a tool its own files only.\n"


def changed_files(worktree: str) -> list[str]:
    """-> the sorted regular files of WORKTREE that differ from HEAD: new ones included, deleted ones, ignored ones and links left out."""
    listed = [gitx.run(worktree, "diff", "--name-only", "-z", "HEAD"), gitx.run(worktree, "ls-files", "--others", "--exclude-standard", "-z")]
    names = {name for out in listed if out.returncode == 0 for name in out.stdout.split("\0") if name}
    paths = {name: os.path.join(worktree, name) for name in names}
    return sorted(name for name, path in paths.items() if os.path.isfile(path) and not os.path.islink(path))


def _filled(cmd: str, files: list[str]) -> str:
    """-> CMD with FILES in place of its fields. A part of a `&&` chain whose fields take none of FILES is left out; "" when no part is left."""

    def of(m: re.Match) -> list[str]:
        exts = tuple(f".{ext}" for ext in m[1].split(",") if ext) if m[1] else ("",)
        return [f for f in files if f.endswith(exts)]

    parts = [part for part in cmd.split(PART_SEP) if all(of(m) for m in FILES_RE.finditer(part))] if FILES_RE.search(cmd) else [cmd]
    return PART_SEP.join(FILES_RE.sub(lambda m: shlex.join(of(m)), part) for part in parts)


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
    filled = _filled(cmd, files)
    if not filled:
        return ""
    passed, tail = worktree_check.run_check(filled, worktree)
    hint = ALL_FILES_HINT if any(not m[1] for m in FILES_RE.finditer(cmd)) else ""
    return "" if passed else f"wt.py commit: the autofix `{cmd}` exited red in {worktree}; the commit goes on.\n{hint}{tail}"
