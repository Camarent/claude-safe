"""The live log of a driver run: a tee process per output fd copies everything the run writes into the run's live log file, so `tail -f` follows the run.

The tee is a child process, not a thread, so it keeps copying across an execve of the driver (driver_reexec). The fds are restored when the scope exits, which closes the pipe and lets the tee end. Errors of the tee are logged by class and never change the run.
"""

import logging
import os
import subprocess
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from typing import NamedTuple

from .configuration.backlog_loop import LIVE_LOG_TEE, LIVE_LOG_TEE_WAIT_S

logger = logging.getLogger(__name__)

STDOUT_FD = 1  # the fd of the run's standard output
STDERR_FD = 2  # the fd of the run's standard error


class _Tee(NamedTuple):
    """One running tee: the fd it copies, the saved original of that fd (the tee's stdout too), and the process."""

    fd: int
    saved: int
    proc: subprocess.Popen[bytes]


def _close(fd: int) -> None:
    """Close FD when it was opened; a negative FD never was."""
    if fd >= 0:
        os.close(fd)


def _start_tee(path: str, fd: int) -> _Tee | None:
    """-> the tee of FD into PATH, with FD now writing into the tee's pipe; None when the tee cannot start (logged by class, FD unchanged, nothing left open)."""
    saved = -1
    read_fd = -1
    write_fd = -1
    proc: subprocess.Popen[bytes] | None = None
    try:
        saved = os.dup(fd)
        read_fd, write_fd = os.pipe()
        proc = subprocess.Popen([*LIVE_LOG_TEE, path], stdin=read_fd, stdout=saved, start_new_session=True)
        os.dup2(write_fd, fd)
        return _Tee(fd, saved, proc)
    except (OSError, ValueError) as err:  # the live log must not change the run: the errors of dup, pipe and Popen are logged by class
        logger.error("live log tee failed: %s", type(err).__name__)
        if proc is not None:
            proc.kill()
            proc.wait()
        _close(saved)
        return None
    finally:
        _close(read_fd)
        _close(write_fd)


def _stop_tee(tee: _Tee) -> None:
    """Restore the fd of TEE (closing the pipe, so the tee sees the end), wait for the tee with a timeout, then drop the saved copy. Errors are logged by class and the wait goes on."""
    try:
        os.dup2(tee.saved, tee.fd)
    except OSError as err:
        logger.error("live log tee restore failed: %s", type(err).__name__)
    try:
        try:
            tee.proc.wait(timeout=LIVE_LOG_TEE_WAIT_S)
        except subprocess.TimeoutExpired:
            tee.proc.kill()
            tee.proc.wait()
            logger.error("live log tee killed after timeout")
    except OSError as err:
        logger.error("live log tee wait failed: %s", type(err).__name__)
    _close(tee.saved)


@contextmanager
def tee_output(path: str, fds: Sequence[int] = (STDOUT_FD, STDERR_FD)) -> Generator[None]:
    """Copy what the process writes to each of FDS into the file at PATH while the scope runs; the fds keep writing to the terminal too. On exit the fds are restored and the tees are waited for, at most LIVE_LOG_TEE_WAIT_S each. A tee that cannot start is logged by class and the fd stays as it was; an error at exit is logged by class and never raised."""
    tees: list[_Tee] = []
    try:
        for fd in fds:
            tee = _start_tee(path, fd)
            if tee is not None:
                tees.append(tee)
        yield
    finally:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except OSError as err:
                logger.error("live log flush failed: %s", type(err).__name__)
        for tee in reversed(tees):
            _stop_tee(tee)
