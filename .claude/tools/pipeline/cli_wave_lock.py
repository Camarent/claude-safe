"""The lock files of the wave driver: a flock on an open file, one driver per stage and one per main checkout. cli_wave re-exports these names."""

import contextlib
import fcntl
import os
import time

from . import gitx
from .configuration import CHECKOUT_LOCK, LOCK_RETRY_MAX, LOCK_RETRY_S, WORK_DIR, repo_path

_HELD: dict[str, int] = {}  # lock path -> open fd; the kernel lock lives as long as the fd, so a dead driver never leaves a stale lock


def _flock_ex(fd) -> bool:
    """-> True when the exclusive flock on `fd` is taken. EWOULDBLOCK may come from another driver (a real holder: refused after the retries) or from a probe (other_driver) that holds the lock shared for a moment: the retries let that probe finish."""
    for attempt in range(LOCK_RETRY_MAX + 1):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:  # EWOULDBLOCK: another open file description holds it (another driver, a probe, or this process already)
            if attempt == LOCK_RETRY_MAX:
                return False
            time.sleep(LOCK_RETRY_S)
        else:
            return True
    return False


def _take_lock(lock):
    """-> True when this process now holds the lock `lock` (flock on the open file). The kernel drops it when the process dies, so there is no stale-lock check, no pid reuse and no takeover guard.
    The file holds the pid for humans. A file that was removed between our open and our lock (the holder released it) is not the lock any more: open again."""
    while True:
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        if not _flock_ex(fd):
            os.close(fd)
            return False
        try:
            same = os.fstat(fd).st_ino == os.stat(lock).st_ino
        except FileNotFoundError:
            same = False
        if not same:
            os.close(fd)
            continue
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode())
        _HELD[lock] = fd
        return True


def _release_lock(lock):
    """Give the lock back: remove the file while the lock is held, then close (drops the flock). A lock this process does not hold is left alone."""
    fd = _HELD.pop(lock, None)
    if fd is None:
        return
    with contextlib.suppress(OSError):
        os.remove(lock)
    os.close(fd)


def _checkout_lock(a):
    """-> the lock file of the main checkout that a stage switches branches in. A git checkout keeps it in its git dir, shared by every stage on that repo; otherwise it sits in the workspace's WORK_DIR."""
    repo = repo_path(a.dir)
    if os.path.exists(os.path.join(repo, ".git")):
        return os.path.join(gitx.out(repo, "rev-parse", "--absolute-git-dir"), CHECKOUT_LOCK)
    return os.path.join(a.dir, WORK_DIR, CHECKOUT_LOCK)
