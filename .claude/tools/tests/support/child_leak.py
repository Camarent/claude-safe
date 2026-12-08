"""Find child processes of this process that are still alive: a test that starts a process and does not stop it leaves one behind."""

import os
from pathlib import Path

PROC = Path("/proc")
ZOMBIE = "Z"


def live_children(pid: int | None = None, proc: Path = PROC) -> list[tuple[int, str]]:
    """-> (pid, command line) of every non-zombie direct child of PID (default: this process), read from PROC. [] when PROC is missing (not Linux)."""
    parent = os.getpid() if pid is None else pid
    found: list[tuple[int, str]] = []
    if not proc.is_dir():
        return found
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
            state, ppid = stat.rsplit(")", 1)[1].split()[:2]  # the command sits in parentheses and may hold spaces
            if int(ppid) != parent or state == ZOMBIE:
                continue
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except (OSError, ValueError, IndexError):
            continue  # the process ended while we looked
        found.append((int(entry.name), cmdline))
    return sorted(found)
