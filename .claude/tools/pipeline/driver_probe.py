"""Probe for a live wave driver of another stage. A leaf module: stdlib and `configuration` only, so cli_orch can use it without importing cli_wave (which imports the orch side and would close a cycle)."""

import fcntl
import os
from pathlib import Path

from .configuration import STAGE_LOCK, WORK_DIR


def other_driver(a_dir, own) -> str | None:
    """-> the stage of another live driver (its STAGE_LOCK is flock-held), else None. A probe only: a shared flock taken and dropped at once, the lock is never taken and no file is created.
    `own` (a stage or a feature) and the stages under it (`own/phases/...`) are not a rival. A lock file left by a dead driver is free: the kernel dropped its flock."""
    root = Path(a_dir, WORK_DIR)
    for lock in sorted(root.glob(f"**/{STAGE_LOCK}")):
        stage = lock.parent.relative_to(root).as_posix()
        if own and (stage == own or stage.startswith(own + "/")):
            continue
        try:
            fd = os.open(lock, os.O_RDONLY)
        except FileNotFoundError:  # released between the glob and the open
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:  # EWOULDBLOCK: a driver holds it exclusively
            return stage
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return None
