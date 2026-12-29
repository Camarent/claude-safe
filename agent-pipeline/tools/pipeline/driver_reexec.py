"""Re-exec of the wave driver after a merge that changed the pipeline tools.

The running driver holds the old code; the restart reads the new one. Driver state is on disk, so the new
process resumes where this one stopped.

Two steps: request_reexec notes the change while a merge runs; the slot loop starts nothing new, waits for
the running steps, then reexec_now replaces the process. A re-exec never kills a running step."""

import hashlib
import os
import sys
from collections.abc import Callable, Mapping, MutableMapping

from . import gitx
from .configuration import REEXEC_ENV, TOOLS_DIR

PENDING: dict[str, str] = {}  # "sha" -> the merge sha of a tools change not yet re-exec'd; module state, like cli_wave_lock._HELD
PYCACHE_DIR = "__pycache__"  # python's bytecode cache: written by running the tools, not part of the installed tools
PYC_SUFFIX = ".pyc"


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


def request_reexec(
    repo: str,
    *,
    changed: Callable[[str], tuple[str | None, list[str]]] = _merge_change,
    environ: MutableMapping[str, str] | None = None,
) -> bool:
    """Note that the last merge of REPO changed a file under the tools dir; nothing is replaced here.

    A merge in another project repo never counts. The env marker holds the merge sha of the last re-exec:
    the same sha is not noted again, so no loop. -> True when a re-exec is now pending (reexec_now runs it)."""
    env = os.environ if environ is None else environ
    head, files = changed(repo)
    if head is None or env.get(REEXEC_ENV) == head:
        return False
    if not any(_under_tools(f) for f in files):
        return False
    PENDING["sha"] = head
    return True


def reexec_pending() -> bool:
    """True when a tools change was noted by request_reexec and no re-exec ran yet."""
    return bool(PENDING)


def tools_fingerprint() -> str:
    """sha256 over the relative path and bytes of every file under TOOLS_DIR; `__pycache__` dirs and `.pyc`
    files are left out, so running the tools does not change it.

    A changed value means the installed tools changed (an install sync wrote them)."""
    digest = hashlib.sha256()
    root = TOOLS_DIR
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != PYCACHE_DIR)
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if name.endswith(PYC_SUFFIX) or not os.path.isfile(full):
                continue
            digest.update(os.path.relpath(full, root).encode("utf-8") + b"\0")
            with open(full, "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()


def reexec_process(*, argv: list[str] | None = None) -> None:
    """Replace this process with the driver run again under the same argv and environment.

    Used after an install sync changed the tools; no env marker is set: the relaunch compares fingerprints
    and stays put when nothing changed. The lock fds are not inheritable (os.open), so the exec drops the
    feature lock and the relaunch takes it again."""
    _execv(list(sys.argv if argv is None else argv), os.environ)


def reexec_now(
    *,
    environ: MutableMapping[str, str] | None = None,
    execute: Callable[[list[str], Mapping[str, str]], None] = _execv,
    argv: list[str] | None = None,
) -> bool:
    """Re-exec the driver when one is pending.

    Call it only with no step running: the process is replaced. -> True when it re-execs (only a fake `execute` returns)."""
    if not PENDING:
        return False
    env = os.environ if environ is None else environ
    env[REEXEC_ENV] = PENDING.pop("sha")
    execute(list(sys.argv if argv is None else argv), env)
    return True
