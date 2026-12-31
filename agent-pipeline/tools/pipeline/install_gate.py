"""The turn-taking of an install sync with the drivers of every project that run the installed tools.

A driver holds the gate file shared while it runs; scripts/sync-claude-config.sh writes only while it holds that file exclusively. A waiting
sync holds the request file: a driver that sees it starts nothing new, lets its steps end and restarts (cli_wave._ask); its fresh process waits
in `enter` until the sync is done. Both are kernel locks on open files: a dead sync or driver never leaves one taken."""

import contextlib
import fcntl
import os
from collections.abc import Callable, Iterator

from .configuration import HOME, INSTALL_GATE_LOCK, INSTALL_MANIFEST, INSTALL_REQUEST_LOCK

_HELD: list[int] = []  # the open gate fd of this process; not inheritable, so a restart gives the gate back
_QUEUED: list[bool] = []  # [True] while this process holds the gate as a run that lets a waiting sync go first


def _open(home: str, name: str) -> int:
    return os.open(os.path.join(home, name), os.O_RDWR | os.O_CREAT, 0o644)


def _try_shared(fd: int) -> bool:
    """-> True when the shared lock on FD is taken, False while a sync holds the file."""
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _shared(fd: int) -> bool:
    """Take the shared lock on FD, after the sync that holds the file. -> True when it had to wait."""
    if _try_shared(fd):
        return False
    print("waiting: a sync of the installed pipeline runs; this run goes on when it is done", flush=True)
    fcntl.flock(fd, fcntl.LOCK_SH)
    return True


def enter(*, queue: bool = True, home: str = HOME) -> bool:
    """Hold the gate until this process ends. -> True when a sync ran meanwhile: the modules loaded so far may be old, so the caller restarts.
    QUEUE: let a waiting sync go first. False for a child of a driver that holds the gate (its early planner, or a run an
    agent session started): the sync waits for that driver, and the driver for the child."""
    if _HELD or not os.path.exists(os.path.join(home, INSTALL_MANIFEST)):
        return False
    waited = False
    if queue:
        request = _open(home, INSTALL_REQUEST_LOCK)
        try:
            waited = _shared(request)
        finally:
            os.close(request)
    gate = _open(home, INSTALL_GATE_LOCK)
    waited = _shared(gate) or waited
    _HELD.append(gate)
    _QUEUED[:] = [queue]
    return waited


def leave() -> None:
    """Give the gate back. No effect when this process does not hold it."""
    while _HELD:
        os.close(_HELD.pop())


def sync_waits(home: str = HOME) -> bool:
    """-> True when a sync waits for this process to give the gate back. False for a run that did not queue: its restart would not let the sync in."""
    if not (_HELD and _QUEUED[0]):
        return False
    request = _open(home, INSTALL_REQUEST_LOCK)
    try:
        return not _try_shared(request)
    finally:
        os.close(request)


@contextlib.contextmanager
def opened() -> Iterator[None]:
    """The gate is free inside the block, for a sync this process runs itself between two steps. The file stays open: that shows other syncs
    that this driver takes part (ungated_driver in the sync script)."""
    for fd in _HELD:
        fcntl.flock(fd, fcntl.LOCK_UN)
    try:
        yield
    finally:
        for fd in _HELD:
            _shared(fd)


def held_during(make_fixer: Callable, *, changed: Callable[[], bool], restart: Callable[[], None]) -> Callable:
    """MAKE_FIXER (work dir -> fixer runner) with the gate held during each fixer run: the parent of a driver holds it at no other time.
    CHANGED() True: the tools differ from the ones this parent loaded, so RESTART() replaces it before the session starts. The run history is on
    disk: the relaunched driver stops at the same ask, and the new parent starts the fixer. An extra attempt (BRIEF) goes on without a restart,
    which would count the failed run before it as the last one."""

    def make(work_dir):
        run_fixer = make_fixer(work_dir)

        def run(stage, asks, reports, brief=""):
            enter()
            try:
                if not brief and changed():
                    leave()
                    restart()
                return run_fixer(stage, asks, reports, brief)
            finally:
                leave()

        return run

    return make
