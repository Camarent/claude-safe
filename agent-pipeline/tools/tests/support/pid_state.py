"""Ask whether a process still runs, when it may exit at any moment, also between two looks at /proc."""

import contextlib
import os
import signal
import time
from pathlib import Path

PROC = Path("/proc")
ZOMBIE = "Z"
POLL_SECONDS = 0.02


def pid_gone(pid: int, proc: Path = PROC) -> bool:
    """True when process PID has exited; a zombie counts as gone (killed, its parent has not reaped it yet).

    One read decides, with no exists() check before it: a process that ends before the open gives FileNotFoundError, and one that ends between the open and
    the read gives ProcessLookupError."""
    try:
        stat = (proc / str(pid) / "stat").read_text(encoding="utf-8")
    except (FileNotFoundError, ProcessLookupError):
        return True
    return stat.rsplit(")", 1)[1].split()[0] == ZOMBIE  # the command sits in parentheses and may hold spaces


def pid_gone_within(pid: int, seconds: float) -> bool:
    """True when process PID is gone within SECONDS: a SIGKILL lands a moment after the kill call returns."""
    deadline = time.monotonic() + seconds
    while not pid_gone(pid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)
    return True


def kill_if_alive(pid: int) -> None:
    """SIGKILL process PID unless it is gone; one that ends just before the kill is fine."""
    if not pid_gone(pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
