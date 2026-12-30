"""Memory limit of one gate or test run: qrun and the pre-review test run stop a command whose process tree holds more than its share of the host
memory, so the run fails alone and the kernel never has to pick a victim among the session, the loop and the driver."""

import contextlib
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterable

from . import proc_tree
from .configuration import GATE_SLOTS_DEFAULT, RUN_MEMORY_FREE_SHARE, RUN_MEMORY_POLL_S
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
    """-> the most MB one run may hold now: the `run_memory_share` tool setting times the memory of the host, divided by GATE_SLOTS_DEFAULT while less than
    RUN_MEMORY_FREE_SHARE of that memory is free; 0.0 when the host does not tell (no limit)."""
    total = _kb_field("/proc/meminfo", "MemTotal")
    limit = tool_setting("RUN_MEMORY_SHARE") * total / KB_PER_MB
    free = _kb_field("/proc/meminfo", "MemAvailable")
    return limit / GATE_SLOTS_DEFAULT if 0 < free < RUN_MEMORY_FREE_SHARE * total else limit


def free_mb() -> float:
    """-> the MB of memory a new process can still get on this host."""
    return _kb_field("/proc/meminfo", "MemAvailable") / KB_PER_MB


def used_mb(pids: Iterable[int]) -> float:
    """-> the memory only the processes PIDS hold, in MB: their private pages (RssAnon) and the largest shared-memory part of one of them (RssShmem: each
    process of a group counts the same pages). Shared libraries and file pages do not count."""
    paths = [f"/proc/{pid}/status" for pid in pids]
    return (sum(_kb_field(p, "RssAnon") for p in paths) + max((_kb_field(p, "RssShmem") for p in paths), default=0)) / KB_PER_MB


def _over(used: float, limit: float) -> str:
    return f"FAILED: memory limit: the command held {used:.0f} MB, over its limit of {limit:.0f} MB (tool setting run_memory_share); it was stopped alone"


@contextlib.contextmanager
def watched(pid: int, limit_now: Callable[[], float] = limit_mb) -> Generator[threading.Event]:
    """Hold what runs below process PID to the limit while the with-block runs, as `communicate` does for one command: over LIMIT_NOW() MB everything below PID
    is killed, one line on stderr says so, and the event this gives is set (the block starts nothing more then)."""
    stopped, ended = threading.Event(), threading.Event()

    def watch() -> None:
        while not ended.wait(RUN_MEMORY_POLL_S):
            used, limit = used_mb(proc_tree.descendants(pid)), limit_now()
            if limit and used > limit:
                stopped.set()
                proc_tree.kill_below(pid)
                sys.stderr.write(_over(used, limit) + "\n")
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield stopped
    finally:
        ended.set()
        watcher.join()


def communicate(p: subprocess.Popen, wait: float, pids: Callable[[], Iterable[int]], limit_now: Callable[[], float]) -> bytes:
    """-> the output of P, waited for at most WAIT seconds (subprocess.TimeoutExpired as p.communicate gives it). The memory of PIDS() is read every
    RUN_MEMORY_POLL_S; over LIMIT_NOW() MB raises MemoryLimitError. The caller kills the tree in both cases. A limit of 0.0: no limit."""
    end = time.monotonic() + wait
    while True:
        left = max(0.0, end - time.monotonic())
        try:
            return p.communicate(timeout=min(left, RUN_MEMORY_POLL_S))[0]
        except subprocess.TimeoutExpired:
            if left <= RUN_MEMORY_POLL_S:
                raise
        used, limit = used_mb(pids()), limit_now()
        if limit and used > limit:
            raise MemoryLimitError(_over(used, limit))


def run(argv: list[str], cwd: str, wait: float, env: dict[str, str]) -> tuple[int, bytes]:
    """-> (exit status, stdout and stderr) of ARGV run in CWD under the limit. The whole process tree is killed when it passes WAIT seconds
    (subprocess.TimeoutExpired), when it holds too much (MemoryLimitError) and on any other exception."""
    with subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        try:
            out = communicate(p, wait, lambda: [p.pid, *proc_tree.descendants(p.pid)], limit_mb)
        except BaseException:
            proc_tree.kill_tree(p)
            raise
        return p.returncode, out
