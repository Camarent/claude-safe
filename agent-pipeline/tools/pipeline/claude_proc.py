"""Process tracking of the headless `claude` sessions: the live Popen list, the stop flag, the pgid file of a stage and the signal guard that kills every live group. Moved out of claude.py unchanged; claude imports these names back, so its callers keep their paths."""

import contextlib
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Iterator
from typing import Any, NoReturn

from .configuration import INIT_PID, STOP_SIGNALS
from .util import write_text

LIVE: list[subprocess.Popen] = []  # Popen objects (sessions and script steps) this process started and has not yet reaped
STOPPING = False  # set by kill_on_signal: no new session starts once the driver is told to stop
STOP_LATCHED = False  # set with STOPPING but kept when the guard exits: a waiting pool thread still sees the stop during pool shutdown
STOP_SIGNAL = ""  # "SIGTERM (15)": name and number of the stop signal, set by kill_on_signal, "" when no stop came


def track(p) -> subprocess.Popen:
    LIVE.append(p)
    return p


def untrack(p) -> None:
    if p in LIVE:
        LIVE.remove(p)


PGID_LOCK = threading.Lock()  # sessions of one wave start and end on pool threads


def pgid_record(path, pid) -> None:
    """Append PID (a session's process group id: it leads its own group) as one line of the stage's pgid file PATH."""
    with PGID_LOCK, open(path, "a") as f:
        f.write(f"{pid}\n")


def pgid_forget(path, pid) -> None:
    """Drop PID's line from the pgid file PATH; the file goes when no live session is left in it."""
    with PGID_LOCK:
        try:
            with open(path) as f:
                left = [line for line in f if line.strip() != str(pid)]
        except OSError:
            return
        if left:
            write_text(path, "".join(left))
        else:
            os.remove(path)


def kill_group(p) -> None:
    with contextlib.suppress(OSError):
        os.killpg(p.pid, signal.SIGKILL)  # the session leads its own group, so background children die with it


def kill_all() -> None:
    """Kill the process group of every live session or script step (driver stop)."""
    for p in tuple(LIVE):  # snapshot: session threads untrack() from LIVE while the stop handler iterates
        kill_group(p)


def stop_signals(pid: int) -> list[int]:
    """-> the signal numbers that stop a driver running as PID (STOP_SIGNALS). Container init (INIT_PID) ignores SIGHUP: a hangup is not a stop request there."""
    sigs = [getattr(signal, name) for name in STOP_SIGNALS]
    if pid == INIT_PID:
        sigs = [s for s in sigs if s != signal.SIGHUP]
    return sigs


@contextlib.contextmanager
def kill_on_signal() -> Iterator[None]:
    """Driver guard: SIGTERM and SIGINT kill every live session group, then exit. Without it the headless claude sessions outlive the driver and keep editing the job worktree."""
    me: Any = sys.modules[__name__]  # write the module attribute, no `global` (PLW0603)
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum, _frame) -> NoReturn:
        me.STOPPING = True
        me.STOP_LATCHED = True
        me.STOP_SIGNAL = f"{signal.Signals(signum).name} ({int(signum)})"  # a standard handler gets no sender: the signal itself is all we know
        print(f"driver: stop signal {me.STOP_SIGNAL}, killing live sessions", file=sys.stderr)
        kill_all()
        raise SystemExit(128 + signum)

    me.STOP_LATCHED = False
    old = {sig: signal.signal(sig, stop) for sig in stop_signals(os.getpid())}
    try:
        yield
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
        me.STOPPING = False
        me.STOP_SIGNAL = ""
