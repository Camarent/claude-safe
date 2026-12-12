"""Re-exec of the wave driver after a merge that changed the pipeline tools. The running driver holds the old code; the restart reads the new one. Driver state is on disk, so the new process resumes where this one stopped."""

import os
import sys
from collections.abc import Callable, Mapping, MutableMapping

from . import gitx
from .configuration import REEXEC_ENV, TOOLS_DIR


def _merge_change(repo: str) -> tuple[str | None, list[str]]:
    """-> (HEAD sha, absolute paths the last commit changed). Head is None when git cannot tell; the paths are then empty. The repo root is realpath'd once here, so a symlinked repo path still matches; the changed files themselves are not resolved (a tracked symlink keeps its own path)."""
    head = gitx.try_out(repo, "rev-parse", "HEAD")
    names = gitx.try_out(repo, "diff", "--name-only", "HEAD~1", "HEAD")
    if head is None or names is None:
        return None, []
    root = os.path.realpath(repo)
    return head.strip(), [os.path.join(root, n) for n in names.splitlines() if n]


def _under_tools(path: str) -> bool:
    """True when PATH is the tools dir or below it. PATH is already under the realpath'd repo root (see _merge_change); only TOOLS_DIR is resolved here."""
    tools = os.path.realpath(TOOLS_DIR)
    return path == tools or path.startswith(tools + os.sep)


def _execv(argv: list[str], environ: Mapping[str, str]) -> None:
    """Replace this process with `python -I` running the same argv, under the given environment."""
    os.execve(sys.executable, [sys.executable, "-I", *argv], dict(environ))


def reexec_after_merge(
    repo: str,
    *,
    changed: Callable[[str], tuple[str | None, list[str]]] = _merge_change,
    environ: MutableMapping[str, str] | None = None,
    execute: Callable[[list[str], Mapping[str, str]], None] = _execv,
    argv: list[str] | None = None,
) -> bool:
    """Re-exec the driver when the last merge of REPO changed a file under the tools dir. Re-exec happens only when the merged repo holds the tools dir; a merge in another project repo never re-execs. The env marker holds the merge sha of the last re-exec: a restarted driver with the same sha does not re-exec again, so no loop. -> True when it re-execs (only a fake `execute` returns)."""
    env = os.environ if environ is None else environ
    head, files = changed(repo)
    if head is None or env.get(REEXEC_ENV) == head:
        return False
    if not any(_under_tools(f) for f in files):
        return False
    env[REEXEC_ENV] = head
    execute(list(sys.argv if argv is None else argv), env)
    return True
