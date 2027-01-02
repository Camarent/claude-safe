"""Host-wide cap on parallel gate runs: `gate_slots` flock slot files under one folder per user in the system temp dir. A gate command holds one slot while it runs; `held` blocks until a slot is free. The kernel frees a slot when its holder dies, so a crashed run never keeps a slot taken. Slot files are never removed: an open file nobody holds costs nothing. Tests that reach `held` through the default folder leave the files in the temp dir they set up (tests/conftest.py and ptest.py remove that dir at the end of the run)."""

import contextlib
import fcntl
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import NamedTuple

from pipeline.configuration import (
    GATE_HEAVY_SLOTS_DEFAULT,
    GATE_HEAVY_SLOTS_KEY,
    GATE_SLOT_DIR,
    GATE_SLOT_HOLDER_FORMAT,
    GATE_SLOT_HOLDER_UNKNOWN,
    GATE_SLOT_POLL_S,
    GATE_SLOT_TIME_FORMAT,
    GATE_SLOT_WAIT_MAX_S,
    GATE_SLOTS_DEFAULT,
    GATE_SLOTS_KEY,
    GATE_TEST_WORKERS_MIN,
    OVERLOAD_LOAD_PER_CPU,
)

# a `Heavy: yes` line in the task brief: its gate runs take a heavy slot first (slots_of)
HEAVY_YES_RE = re.compile(r"^[ \t]*Heavy[ \t]*:[ \t]*yes\b", re.I | re.M)


class WaitIO(NamedTuple):
    """What a waiter needs from its caller: the poll `sleep`, the `clock` (seconds, monotonic) and the wait-line `log` sink."""

    sleep: Callable[[float], None]
    clock: Callable[[], float]
    log: Callable[[str], None]


class WaitBudget:
    """The seconds one step may still wait for slots. Every wait of the step takes from it, so many short gate runs cannot use up the step's time limit."""

    def __init__(self, seconds: float) -> None:
        self.left = seconds

    def take(self, seconds: float) -> None:
        self.left = max(0.0, self.left - seconds)


@dataclass(frozen=True)
class Slots:
    """What the gate runs of one step take: a normal slot out of `normal` (0 = no cap), first a heavy one out of `heavy` (None = not heavy), and the
    `wait` budget they share."""

    normal: int
    heavy: int | None = None
    wait: WaitBudget = field(default_factory=lambda: WaitBudget(GATE_SLOT_WAIT_MAX_S))


def fit_cpus(slots: int, cpus: int | None) -> int:
    """-> SLOTS cut to the runs that fit CPUS: each run in a slot starts at least GATE_TEST_WORKERS_MIN test workers, and all of them together stay
    at or under the load that counts as an overload (OVERLOAD_LOAD_PER_CPU per CPU). At least 1; no cap (0 or less) stays no cap."""
    return min(slots, max(1, int(OVERLOAD_LOAD_PER_CPU * (cpus or 1)) // GATE_TEST_WORKERS_MIN))


def slot_dir() -> str:
    """-> the folder of the slot files: one per user, so another user's files never block this one (0o644 files are not writable by others)."""
    return os.path.join(tempfile.gettempdir(), GATE_SLOT_DIR, str(os.getuid()))


def _stderr_line(line: str) -> None:
    """The default log sink of held: one line on stderr."""
    sys.stderr.write(line + "\n")


def _write_holder(fd: int) -> None:
    """Replace the text of the held slot file `fd` with who holds it: pid, working folder and start time (wall clock)."""
    text = GATE_SLOT_HOLDER_FORMAT.format(pid=os.getpid(), cwd=os.getcwd(), started=time.strftime(GATE_SLOT_TIME_FORMAT))
    os.ftruncate(fd, 0)
    os.write(fd, text.encode())


def _holder_text(path: str) -> str:
    """-> the holder text of slot file `path` (read without the flock), or GATE_SLOT_HOLDER_UNKNOWN when it is empty or unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read().strip()
    except OSError:
        return GATE_SLOT_HOLDER_UNKNOWN
    return text or GATE_SLOT_HOLDER_UNKNOWN


def holder_pid(path: str) -> int:
    """-> the pid in the holder text of slot file `path`, 0 when it names none."""
    found = re.search(r"\bpid (\d+)", _holder_text(path))
    return int(found[1]) if found else 0


def try_slot(path: str) -> int | None:
    """-> the open fd holding the flock of slot file `path`, or None when another holder has it. The holder writes its text once it holds the flock."""
    # O_NOFOLLOW: a slot path that is a symlink (planted in the shared temp dir) raises ELOOP, never truncates its target
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:  # EWOULDBLOCK: another open file description holds this slot
        os.close(fd)
        return None
    try:
        _write_holder(fd)
    except BaseException:  # a failed write must not keep the flock for the process lifetime
        os.close(fd)
        raise
    return fd


def _take(paths: list[str]) -> int | None:
    """-> the fd of the first free slot in `paths`, or None when all are held."""
    for path in paths:
        fd = try_slot(path)
        if fd is not None:
            return fd
    return None


def _acquire(folder: str, prefix: str, kind: str, count: int, waits: WaitIO, budget: WaitBudget | None = None) -> int | None:
    """-> None when no slot freed before BUDGET was used up (None = no limit), logged; else the fd of one free `{prefix}-{i}` slot file in `folder`, out of
    `count`; waits (`waits.sleep`) until one frees.
    `kind` names the slot in the log lines. A waiter logs one line when it starts to wait (the holder text of each slot)
    and one line when it gets a slot (the seconds waited, by `waits.clock`); a free slot logs nothing."""
    os.makedirs(folder, exist_ok=True)
    paths = [os.path.join(folder, f"{prefix}-{i}") for i in range(count)]
    fd = _take(paths)
    if fd is not None:
        return fd
    started = waits.clock()
    holders = "; ".join(f"{os.path.basename(path)} held by {_holder_text(path)}" for path in paths)
    waits.log(f"gate waits for a {kind}: {holders}")
    while fd is None:  # all held: retry every slot, so any slot that frees wakes the waiter
        waited = waits.clock() - started
        if budget is not None and waited >= budget.left:
            budget.take(waited)
            waits.log(f"gate runs without a {kind}: none was free after {waited:.0f}s, and the step's wait budget is used up")
            return None
        waits.sleep(GATE_SLOT_POLL_S)
        fd = _take(paths)
    waited = waits.clock() - started
    if budget is not None:
        budget.take(waited)
    waits.log(f"gate got a {kind} after {waited:.1f}s")
    return fd


@contextlib.contextmanager
def held(
    n: int,
    base: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
    heavy_n: int | None = None,
    log: Callable[[str], None] = _stderr_line,
    clock: Callable[[], float] = time.monotonic,
    budget: WaitBudget | None = None,
) -> Generator[bool]:
    """Give True, or False when the budget ran out before the block had every slot it asked for. Hold one of the `n` slots under `base` (default slot_dir()) for the with-block. Waits (calls `sleep` every GATE_SLOT_POLL_S) until any slot is free. `n` <= 0 = no cap: no normal slot is held.
    `heavy_n` (None or <= 0 = not heavy): first take one of the `heavy_n` heavy slots, then the normal slot. Every heavy runner takes heavy before normal, so no two runners wait on each other in a cycle. Both are released when the with-block ends, the heavy slot last.
    `log` gets the wait lines (default: stderr); `clock` (seconds, monotonic) times the wait.
    `budget`: the seconds the step may still wait, for the heavy and the normal slot together; at its end the block runs without the slot, so the waits never
    use up the time limit of the step around them (the memory limit of each run, run_memory, still holds). None (a lock) waits without a limit."""
    heavy_fd = None
    waits = WaitIO(sleep, clock, log)
    try:
        if heavy_n is not None and heavy_n > 0:
            heavy_fd = _acquire(base or slot_dir(), "heavy", "heavy slot", heavy_n, waits, budget)
        normal_fd, got = None, heavy_n is None or heavy_n <= 0 or heavy_fd is not None
        try:
            if n > 0:
                normal_fd = _acquire(base or slot_dir(), "slot", "slot", n, waits, budget)
                got = got and normal_fd is not None
            yield got
        finally:
            if normal_fd is not None:
                os.close(normal_fd)  # closing the fd drops the flock
    finally:
        if heavy_fd is not None:
            os.close(heavy_fd)


def slots_of(text, cfg) -> Slots:
    """-> the slots the gate runs of one step take, with one new wait budget for all of them: call it once per step. A task is heavy when its
    brief has a `Heavy: yes` line; a heavy run takes one of the `gate_heavy_slots` heavy slots first, None when not heavy."""
    heavy = bool(HEAVY_YES_RE.search(text))
    slots = cfg.get(GATE_SLOTS_KEY)  # None: not set by the project, so the default is cut to the CPUs; a project count is kept
    normal = fit_cpus(GATE_SLOTS_DEFAULT, os.cpu_count()) if slots is None else slots
    return Slots(normal, cfg.get(GATE_HEAVY_SLOTS_KEY, GATE_HEAVY_SLOTS_DEFAULT) if heavy else None)
