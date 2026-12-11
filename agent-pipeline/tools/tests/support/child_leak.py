"""Find child processes of this process that are still alive: a test that starts a process and does not stop it leaves one behind."""

import os
import subprocess
from collections.abc import Callable, Set
from pathlib import Path
from unittest import mock

PROC = Path("/proc")
ZOMBIE = "Z"

_STARTED: set[int] = set()
_ORIGINAL_FORK = os.fork
_stops: list[Callable[[], object]] = []


class _RecordingPopen(subprocess.Popen):
    """Popen that records the pid of every child it starts."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _STARTED.add(self.pid)


def _fork_recording() -> int:
    pid = _ORIGINAL_FORK()
    if pid:  # the parent side only; the child gets 0
        _STARTED.add(pid)
    return pid


def _spawn_recording(spawn: Callable[..., int]) -> Callable[..., int]:
    def recording(*args, **kwargs) -> int:
        pid = spawn(*args, **kwargs)
        _STARTED.add(pid)
        return pid

    return recording


def install_start_recorder() -> bool:
    """Record the pid of each child this process starts (Popen, fork, posix_spawn, posix_spawnp) until remove_start_recorder.
    -> True when this call installed it; False (no-op) when it was already installed, so the installer owns the removal."""
    if _stops:
        return False
    targets: list[tuple[object, str, object]] = [
        (subprocess, "Popen", _RecordingPopen),
        (os, "fork", _fork_recording),
        (os, "posix_spawn", _spawn_recording(os.posix_spawn)),
        (os, "posix_spawnp", _spawn_recording(os.posix_spawnp)),
    ]
    for module, name, new in targets:
        patcher = mock.patch.object(module, name, new)
        patcher.start()
        _stops.append(patcher.stop)
    return True


def remove_start_recorder() -> None:
    """Undo install_start_recorder and forget the recorded pids. No-op when not installed."""
    while _stops:
        _stops.pop()()
    _STARTED.clear()


def started_pids() -> frozenset[int]:
    """Pids of the children this process started while the recorder was installed."""
    return frozenset(_STARTED)


def live_children(pid: int | None = None, proc: Path = PROC, started: Set[int] | None = None) -> list[tuple[int, str]]:
    """-> (pid, command line) of every non-zombie direct child of PID (default: this process), read from PROC. [] when PROC is missing (not Linux).
    started: when given, only children whose pid is in it (the ones this process started); None lists all."""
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
            if int(ppid) != parent or state == ZOMBIE or (started is not None and int(entry.name) not in started):
                continue
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except (OSError, ValueError, IndexError):
            continue  # the process ended while we looked
        found.append((int(entry.name), cmdline))
    return sorted(found)
