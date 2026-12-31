"""One pool of test workers for all test runs of this user on the host. A run takes some workers of the pool, no more than the free memory can hold, and gives
them back when it ends; a run that finds too few, or too little free memory, waits. A worker is a flock file, so the workers of a dead run are free at once.
Beside the pool there is one spare worker per CPU that only a small run may take: heavy runs that hold the whole pool for minutes never keep it waiting."""

import contextlib
import os
import sys
import time
from collections.abc import Callable, Generator, Mapping
from typing import NamedTuple

from . import gate_slots, run_memory
from .configuration import ENV_TEST_WORKERS, GATE_TEST_WORKERS_MIN, OVERLOAD_LOAD_PER_CPU, QRUN_TMP_BASE, TEST_WORKER_ENV_NAMES
from .configuration.gate_runs import ENV_WORKERS_HELD, WORKER_POLL_S, WORKER_POOL_DIR, WORKER_START_S, WORKER_WAIT_MAX_S
from .configuration.literals import tool_setting
from .gate_workers import jobs_default

_ONE_AT_A_TIME = "pool"  # the lock file of one attempt: two runs that start together must not count the same free memory


class Host(NamedTuple):
    """What the pool reads from the host; `base` is the folder of the worker files (not TMPDIR: every session has its own)."""

    base: str = os.path.join(QRUN_TMP_BASE, f"{WORKER_POOL_DIR}-{os.getuid()}")
    cpus: int = os.cpu_count() or 1
    free_mb: Callable[[], float] = run_memory.free_mb
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    wall: Callable[[], float] = time.time


def _close(fds: list[int]) -> None:
    for fd in fds:
        os.close(fd)


def _attempt(host: Host, wanted: int, worker_mb: float) -> list[int]:
    """-> the worker files taken now, at most WANTED: the free ones, no more than the free memory holds at WORKER_MB each. The spare ones after the pool are
    for a run that wants fewer than GATE_TEST_WORKERS_MIN. A run that took its workers less than WORKER_START_S ago has not filled its memory yet, so its
    workers count as memory in use."""
    lock = gate_slots.try_slot(os.path.join(host.base, _ONE_AT_A_TIME))
    if lock is None:
        return []
    taken, starting = [], 0
    pool = max(1, int(OVERLOAD_LOAD_PER_CPU * host.cpus))
    usable = pool + host.cpus if wanted < GATE_TEST_WORKERS_MIN else pool
    try:
        for i in range(pool + host.cpus):
            path = os.path.join(host.base, f"worker-{i}")
            fd = gate_slots.try_slot(path)
            if fd is not None and i < usable:
                taken.append(fd)
            elif fd is not None:
                os.close(fd)
            elif host.wall() - os.path.getmtime(path) < WORKER_START_S:
                starting += 1
        room = max(0, min(wanted, int(host.free_mb() / worker_mb) - starting))
        _close(taken[room:])
        return taken[:room]
    finally:
        os.close(lock)


def _take(host: Host, wanted: int, worker_mb: float) -> list[int]:
    """-> the worker files of a run that asks for WANTED. Fewer than GATE_TEST_WORKERS_MIN of them are given back and asked for again, for WORKER_WAIT_MAX_S at
    most; then the run goes on with what there is, so a full host slows a run and never stops it."""
    os.makedirs(host.base, mode=0o700, exist_ok=True)
    enough, started = min(wanted, GATE_TEST_WORKERS_MIN), host.clock()
    fds = _attempt(host, wanted, worker_mb)
    if len(fds) >= enough:
        return fds
    sys.stderr.write(f"test run waits for {enough} test workers: {len(fds)} free, {host.free_mb():.0f} MB of memory free\n")
    while len(fds) < enough and host.clock() - started < WORKER_WAIT_MAX_S:
        _close(fds)
        host.sleep(WORKER_POLL_S)
        fds = _attempt(host, wanted, worker_mb)
    sys.stderr.write(f"test run starts with {max(1, len(fds))} of {wanted} test workers after {host.clock() - started:.0f}s\n")
    return fds


@contextlib.contextmanager
def held(environ: Mapping[str, str], host: Host | None = None, wanted: int | None = None) -> Generator[dict[str, str]]:
    """Hold the workers of one test run for the with-block; -> the env values for its command: the worker count, only when it is lower than one per CPU,
    and the mark that a run inside this one takes none. The run asks for WANTED workers, but no more than the count in ENVIRON (else one per CPU).
    Such an inner run and tool setting `test_worker_mb` 0 hold nothing."""
    if environ.get(ENV_WORKERS_HELD):
        yield {}
        return
    mark = {ENV_WORKERS_HELD: str(os.getpid())}
    worker_mb = tool_setting("TEST_WORKER_MB")
    if not worker_mb:
        yield mark
        return
    host = host or Host()
    asked = max(1, min(jobs_default(environ, host.cpus), host.cpus if wanted is None else wanted))
    try:
        fds = _take(host, asked, worker_mb)
    except OSError as e:  # no usable pool folder: the run goes on without the pool
        sys.stderr.write(f"test run without the shared worker pool: {e}\n")
        yield mark
        return
    try:
        count = max(1, len(fds))
        yield {**mark, **(dict.fromkeys(TEST_WORKER_ENV_NAMES, str(count)) if count < host.cpus else {})}
    finally:
        _close(fds)


def granted(env: Mapping[str, str], wanted: int) -> int:
    """-> the worker count of a run that asked for WANTED and got the values ENV from `held`."""
    return min(wanted, int(env.get(ENV_TEST_WORKERS, wanted)))
