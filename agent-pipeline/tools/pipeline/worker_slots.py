"""Host-wide cap on test workers: every ptest run on the host takes one slot per test file it runs, so runs of several drivers share one cap.

A slot is a flock on a file in one fixed folder per user. The kernel frees it when its holder dies, so a killed run keeps nothing. A worker starts
when fewer slots than CPUs are held and the free memory holds one more worker beside the reserve; else it waits. One worker may always run: a host
that is short of memory for another reason gets slow, never stuck."""

import contextlib
import fcntl
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from typing import NamedTuple, TypeVar

from pipeline.configuration import (
    ENV_IN_PTEST,
    ENV_TEST_RESERVE_MB,
    ENV_TEST_WORKER_MB,
    QRUN_TMP_BASE,
    TEST_RESERVE_MB_DEFAULT,
    TEST_SLOT_DIR,
    TEST_SLOT_POLL_S,
    TEST_SLOT_SETTLE_S,
    TEST_WORKER_MB_DEFAULT,
)
from pipeline.session_procs import ancestors
from pipeline.util import read_text

MEMINFO = "/proc/meminfo"
PID_NAMESPACE = "/proc/self/ns/pid"  # a link whose text names the pid namespace
MEM_AVAILABLE = "MemAvailable:"  # the MEMINFO line: kB that new processes can use without swapping
KB_PER_MB = 1024
ADMISSION_FILE = "admission"  # its flock makes one worker at a time count the slots and take one

T = TypeVar("T")
_said = threading.Event()  # the wait line of this run was printed


class Limits(NamedTuple):
    """What decides whether one more worker may start: the most workers at once, the MB one worker needs, the MB left to the host, and the seconds a
    new worker needs to reach its memory use."""

    workers: int
    worker_mb: int
    reserve_mb: int
    settle_s: float


def _env_mb(name: str, default: int) -> int:
    """-> the positive integer of env NAME, else DEFAULT."""
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def host_limits() -> Limits:
    """-> the limits of this host: one worker per CPU, the memory figures from the settings or their env overrides."""
    return Limits(
        os.cpu_count() or 1,
        _env_mb(ENV_TEST_WORKER_MB, TEST_WORKER_MB_DEFAULT),
        _env_mb(ENV_TEST_RESERVE_MB, TEST_RESERVE_MB_DEFAULT),
        TEST_SLOT_SETTLE_S,
    )


def available_mb() -> int | None:
    """-> the MB of memory new processes can use, None on a host that does not say."""
    try:
        with open(MEMINFO, encoding="utf-8") as handle:
            return next((int(line.split()[1]) // KB_PER_MB for line in handle if line.startswith(MEM_AVAILABLE)), None)
    except OSError:
        return None


def may_start(held: int, starting: int, free_mb: int | None, limits: Limits) -> bool:
    """-> True when one more worker may start beside HELD workers, STARTING of which do not use their memory yet. FREE_MB None: memory is no limit."""
    if held == 0:
        return True
    if held >= limits.workers:
        return False
    return free_mb is None or free_mb - limits.reserve_mb - starting * limits.worker_mb >= limits.worker_mb


def slot_dir() -> str:
    """-> the folder of the slot files, the same for every run of this user."""
    return os.path.join(QRUN_TMP_BASE, TEST_SLOT_DIR, str(os.getuid()))


def _holder(pid: int) -> str:
    """-> the name of process PID in a slot file: its pid and the pid namespace, since two sandboxes can use the same pid."""
    try:
        return f"{os.readlink(PID_NAMESPACE)} {pid}"
    except OSError:
        return str(pid)


def _open(path: str) -> int:
    """-> an fd of the lock file PATH, made when it is absent; a planted symlink is refused."""
    return os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)


def _lock(fd: int) -> bool:
    """-> True when FD now holds the flock of its file, False when another holder has it."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _release(fd: int) -> None:
    """Free the flock of FD and close it. The unlock is explicit: a process that another thread forks at this moment holds a copy of FD until its exec,
    and a close alone would leave the slot taken for that time."""
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _take(folder: str, limits: Limits, free_mb: Callable[[], int | None]) -> int | None:
    """-> the fd of the slot this worker now holds, None when it must wait. The caller holds the admission lock. The mtime of a slot file is the start
    of its holder."""
    mine, held, starting = None, 0, 0
    for n in range(limits.workers):
        fd = _open(os.path.join(folder, f"slot-{n}"))
        got = _lock(fd)
        if got and mine is None:
            mine = fd
            continue
        if not got:
            held += 1
            starting += time.time() - os.fstat(fd).st_mtime < limits.settle_s
        _release(fd)
    if mine is None:
        return None
    if not may_start(held, starting, free_mb(), limits):
        _release(mine)
        return None
    os.ftruncate(mine, 0)
    os.write(mine, _holder(os.getpid()).encode())
    os.utime(mine)
    return mine


def inside_worker(folder: str, limits: Limits, above: set[str]) -> bool:
    """-> True when one of the processes ABOVE this run holds a slot of FOLDER: a test started this run, and that slot covers it. To wait for another
    one could wait for ever: its holder waits for this run. A file nobody holds keeps the name of its last holder, so the flock decides."""
    for n in range(limits.workers):
        path = os.path.join(folder, f"slot-{n}")
        with contextlib.suppress(OSError):
            if read_text(path) in above:
                fd = _open(path)
                try:
                    if not _lock(fd):
                        return True
                finally:
                    _release(fd)
    return False


@contextlib.contextmanager
def held(folder: str, limits: Limits, free_mb: Callable[[], int | None], sleep: Callable[[float], None], say: Callable[[str], None]) -> Iterator[None]:
    """Hold one slot of FOLDER for the with-block; wait until the host has room. SAY gets one line when the wait starts."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, waited = None, False
    while True:
        with open(_open(os.path.join(folder, ADMISSION_FILE)), "r+b") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            try:
                fd = _take(folder, limits, free_mb)
            finally:
                fcntl.flock(gate, fcntl.LOCK_UN)
        if fd is not None:
            break
        if not waited:
            waited = True
            say(f"ptest: a test worker waits: every slot of the host is taken or memory is low ({free_mb()} MB free)")
        sleep(TEST_SLOT_POLL_S)
    try:
        yield
    finally:
        _release(fd)


def _say_once(line: str) -> None:
    """One wait line per run on stderr: every worker of the run may wait many times."""
    if not _said.is_set():
        _said.set()
        print(line, file=sys.stderr, flush=True)


def in_slot(run: Callable[..., T], *args: object) -> T:
    """-> RUN(*ARGS), run while holding one worker slot of the host. A ptest run started by a test takes none: the worker of that test holds one, also when the
    test gave the run an environment of its own. A slot folder that cannot be used (a read-only temp dir) means no cap, never a failed run."""
    folder, limits = slot_dir(), host_limits()
    if ENV_IN_PTEST in os.environ or inside_worker(folder, limits, {_holder(pid) for pid in ancestors(os.getpid())}):
        return run(*args)
    with contextlib.ExitStack() as stack:
        with contextlib.suppress(OSError):
            stack.enter_context(held(folder, limits, available_mb, time.sleep, _say_once))
        return run(*args)
