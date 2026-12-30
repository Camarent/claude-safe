"""Memory limit of one gate or test run: qrun stops a command whose process tree holds more than its share of the host memory, so the run fails alone
and the kernel never has to pick a victim among the session, the loop and the driver."""

import subprocess
import time
from collections.abc import Callable, Iterable

from .configuration import RUN_MEMORY_POLL_S
from .configuration.literals import tool_setting

KB_PER_MB = 1024


class MemoryLimitError(Exception):
    """The command holds more memory than its limit; the message says how much and names the setting."""


def _kb_field(path: str, field: str) -> int:
    """-> the kB value of the line FIELD of a /proc file, 0 when the file or the line is gone."""
    try:
        with open(path, encoding="utf-8") as f:
            return next((int(line.split()[1]) for line in f if line.startswith(field + ":")), 0)
    except (OSError, ValueError, IndexError):
        return 0


def limit_mb() -> float:
    """-> the most MB one run may hold: the `run_memory_share` tool setting times the memory of the host; 0.0 when the host does not tell (no limit)."""
    return tool_setting("RUN_MEMORY_SHARE") * _kb_field("/proc/meminfo", "MemTotal") / KB_PER_MB


def used_mb(pids: Iterable[int]) -> float:
    """-> the private memory of the processes PIDS in MB (RssAnon: shared libraries and file pages do not count)."""
    return sum(_kb_field(f"/proc/{pid}/status", "RssAnon") for pid in pids) / KB_PER_MB


def communicate(p: subprocess.Popen, wait: float, pids: Callable[[], Iterable[int]], limit: float) -> bytes:
    """-> the output of P, waited for at most WAIT seconds (subprocess.TimeoutExpired as p.communicate gives it). The memory of PIDS() is read every
    RUN_MEMORY_POLL_S; over LIMIT MB raises MemoryLimitError. The caller kills the tree in both cases. LIMIT 0.0: no limit."""
    end = time.monotonic() + wait
    while True:
        left = max(0.0, end - time.monotonic())
        try:
            return p.communicate(timeout=min(left, RUN_MEMORY_POLL_S))[0]
        except subprocess.TimeoutExpired:
            if left <= RUN_MEMORY_POLL_S:
                raise
        used = used_mb(pids())
        if limit and used > limit:
            raise MemoryLimitError(
                f"FAILED: memory limit: the command held {used:.0f} MB, over its limit of {limit:.0f} MB (tool setting run_memory_share); it was stopped alone"
            )
