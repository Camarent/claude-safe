"""One shell command with a time limit in a process group of its own. Nothing it starts stays: the group is killed when the command ends, at the limit, and
when this process dies, also by a SIGKILL that lets no cleanup run here. The command starts only once a watcher of its group runs, so no kill falls between."""

import contextlib
import os
import signal
import subprocess
from collections.abc import Iterator

from .configuration import DRYRUN_SHELL, GROUP_START_LINE, GROUP_WATCH_LINE, TEST_DRAIN_S


def _kill_group(pgid: int) -> None:
    with contextlib.suppress(ProcessLookupError):  # the group already ended
        os.killpg(pgid, signal.SIGKILL)


@contextlib.contextmanager
def _tied(pgid: int) -> Iterator[None]:
    """While the block runs, a shell in a session of its own waits on a pipe that only this process holds: the pipe closes when this process is gone, and the
    shell kills the group PGID."""
    watcher = subprocess.Popen(
        [*DRYRUN_SHELL, GROUP_WATCH_LINE, DRYRUN_SHELL[0], str(pgid)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        yield
    finally:
        watcher.kill()  # before its pipe closes: the group is the caller's to end
        watcher.communicate()


def run(cmd: str, cwd: str, env=None, timeout_s: float | None = None) -> subprocess.CompletedProcess:
    """Run the shell line CMD in CWD; ENV (a dict) is added to the environment. Raises TimeoutExpired at TIMEOUT_S, like subprocess.run."""
    with (
        subprocess.Popen(
            [*DRYRUN_SHELL, GROUP_START_LINE, DRYRUN_SHELL[0], *DRYRUN_SHELL, cmd],
            cwd=cwd,
            env={**os.environ, **(env or {})},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        ) as proc,
        _tied(proc.pid),
    ):
        try:
            out, err = proc.communicate("\n", timeout=timeout_s)  # the line that starts the command
        except subprocess.TimeoutExpired:
            _kill_group(proc.pid)
            with contextlib.suppress(subprocess.TimeoutExpired):  # an escaped child holds the pipes
                proc.communicate(timeout=TEST_DRAIN_S)
            raise
        finally:
            _kill_group(proc.pid)  # before the watcher goes
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
