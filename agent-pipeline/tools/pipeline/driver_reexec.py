"""Re-exec of the wave driver after a merge that changed the pipeline tools. The running driver holds the old code; the restart reads the new one. Driver state is on disk, so the new process resumes where this one stopped."""

import os
import sys
from collections.abc import Callable, Mapping, MutableMapping

from . import gitx
from .configuration import REEXEC_ENV, TOOLS_DIR


def _merge_change(repo: str) -> tuple[str | None, list[str]]:
    """-> (HEAD sha, absolute paths the last commit changed). Head is None when git cannot tell; the paths are then empty."""
    head = gitx.try_out(repo, "rev-parse", "HEAD")
    names = gitx.try_out(repo, "diff", "--name-only", "HEAD~1", "HEAD")
    if head is None or names is None:
        return None, []
    return head.strip(), [os.path.join(repo, n) for n in names.splitlines() if n]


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
    """Re-exec the driver when the last merge of REPO changed a file under the tools dir. The env marker holds the merge sha of the last re-exec: a restarted driver with the same sha does not re-exec again, so no loop. -> True when it re-execs (only a fake `execute` returns)."""
    env = os.environ if environ is None else environ
    head, files = changed(repo)
    if head is None or env.get(REEXEC_ENV) == head:
        return False
    if not any(f == TOOLS_DIR or f.startswith(TOOLS_DIR + os.sep) for f in files):
        return False
    env[REEXEC_ENV] = head
    execute(list(sys.argv if argv is None else argv), env)
    return True
