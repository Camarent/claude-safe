"""Wait out a test or gate timeout of an overloaded host: the run is repeated after each OVERLOAD_WAITS_S wait, so no fixer run
and no retry session pays for it. A timeout on a host that is not loaded is a hung or slow test and is never waited on."""

import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from . import claude_proc
from .configuration import OVERLOAD_LOAD_PER_CPU, OVERLOAD_POLL_S, OVERLOAD_TIMEOUT_RE, OVERLOAD_WAITS_S


@dataclass(frozen=True, slots=True)
class Host:
    """What the wait reads from the host: load averages, CPU count, clock, sleep and the driver's stop flag."""

    load: Callable[[], tuple[float, float, float]] = os.getloadavg
    cpus: Callable[[], int | None] = os.cpu_count
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.monotonic
    stopping: Callable[[], bool] = lambda: claude_proc.STOPPING


HOST = Host()
T = TypeVar("T")


def timed_out(text: str) -> bool:
    """True when TEXT, the output of a run, says a test or gate run hit its time limit."""
    return bool(re.search(OVERLOAD_TIMEOUT_RE, text))


def overloaded(host: Host) -> bool:
    """True when the 5-minute load average is above OVERLOAD_LOAD_PER_CPU per CPU."""
    return host.load()[1] > OVERLOAD_LOAD_PER_CPU * (host.cpus() or 1)


def with_waits(attempt: Callable[[], T], is_timeout: Callable[[T], bool], host: Host = HOST) -> tuple[T, bool]:
    """Run ATTEMPT; while its result is a timeout (IS_TIMEOUT) on an overloaded host, wait and rerun, once per OVERLOAD_WAITS_S entry.
    A driver stop ends the wait with no further run. -> (last result, gave up: still an overload timeout after every wait)."""
    result = attempt()
    for wait in OVERLOAD_WAITS_S:
        if not (is_timeout(result) and overloaded(host)):
            return result, False
        note = f"wave: timeout on an overloaded host (load {host.load()[1]:.1f}): rerun in {wait / 60:.0f} min"
        print(note, file=sys.stderr, flush=True)
        _sleep(wait, host)
        if host.stopping():
            return result, False
        result = attempt()
    return result, is_timeout(result) and overloaded(host)


def _sleep(seconds: float, host: Host) -> None:
    end = host.now() + seconds
    while not host.stopping() and (left := end - host.now()) > 0:
        host.sleep(min(left, OVERLOAD_POLL_S))
