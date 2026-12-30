"""Processes still alive in a POSIX session: the leftovers of a test run that started one and did not stop it."""

import contextlib
import os
import signal
from pathlib import Path

from .configuration import ZOMBIE

PROC = Path("/proc")
STAT_PPID_FIELD = 1  # the parent pid, counted as STAT_SESSION_FIELD
STAT_SESSION_FIELD = 3  # fields after the `)` that closes the command name: state, ppid, pgrp, session


def session_members(sid: int, proc: Path = PROC) -> list[tuple[int, str]]:
    """-> (pid, command line) of every non-zombie process of session SID, read from PROC. [] when PROC is missing (not Linux)."""
    found: list[tuple[int, str]] = []
    if not proc.is_dir():
        return found
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()  # the command sits in parentheses and may hold spaces
            if int(fields[STAT_SESSION_FIELD]) != sid or fields[0] == ZOMBIE:
                continue
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except (OSError, ValueError, IndexError):
            continue  # the process ended while we looked
        found.append((int(entry.name), cmdline))
    return sorted(found)


def kill_members(members: list[tuple[int, str]]) -> None:
    """SIGKILL each member; one that is already gone is fine."""
    for pid, _cmd in members:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def ancestors(pid: int, proc: Path = PROC) -> set[int]:
    """-> the pids of the processes above PID, read from PROC; a process that ended or a missing PROC ends the walk."""
    found: set[int] = set()
    while pid > 1:
        try:
            pid = int((proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()[STAT_PPID_FIELD])
        except (OSError, ValueError, IndexError):
            break
        found.add(pid)
    return found
