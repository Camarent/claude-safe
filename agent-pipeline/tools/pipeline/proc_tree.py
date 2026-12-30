"""The processes below one process, read from /proc (a Linux host), and how to kill them all: the shared part of the runners that bound a command."""

import contextlib
import os
import signal
import subprocess

KILL_ROUNDS = 5  # snapshot-and-kill passes: a process forked between snapshot and kill dies in the next
REAP_S = 5  # seconds to wait for the pipe to close after the kill


def descendants(pid: int) -> list[int]:
    """-> pids of every process below PID, those that left its session or process group included."""
    kids: dict[int, list[int]] = {}
    for e in os.listdir("/proc"):
        if e.isdigit():
            try:
                with open(f"/proc/{e}/stat", encoding="utf-8") as f:
                    kids.setdefault(int(f.read().rsplit(")", 1)[1].split()[1]), []).append(int(e))
            except (OSError, ValueError, IndexError):
                continue
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            out.append(c)
            todo.append(c)
    return out


def kill_below(pid: int) -> None:
    """Kill every process below PID."""
    for _ in range(KILL_ROUNDS):
        pids = descendants(pid)
        if not pids:
            break
        for child in pids:
            with contextlib.suppress(OSError):
                os.kill(child, signal.SIGKILL)


def reap(p: subprocess.Popen) -> bytes:
    """-> the output P gave before it was killed."""
    try:
        return p.communicate(timeout=REAP_S)[0] or b""
    except subprocess.TimeoutExpired:  # a grandchild that left the tree still holds the pipe
        return b""


def kill_tree(p: subprocess.Popen) -> bytes:
    """Kill what runs below P, then P, and reap it; -> its output."""
    kill_below(p.pid)
    p.kill()
    return reap(p)
