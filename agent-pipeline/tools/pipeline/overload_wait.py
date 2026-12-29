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
from .configuration import (
    OVERLOAD_LINE_RED_RE,
    OVERLOAD_LINE_TIMEOUT_RE,
    OVERLOAD_LOAD_PER_CPU,
    OVERLOAD_OUTPUT_RES,
    OVERLOAD_POLL_S,
    OVERLOAD_REPORT_COUNT_RE,
    OVERLOAD_REPORT_RED_RE,
    OVERLOAD_REPORT_TIMEOUT_RE,
    OVERLOAD_WAITS_S,
)


@dataclass(frozen=True, slots=True)
class Host:
    """What the wait reads from the host: load averages, CPU count, clock, sleep and the driver's stop flag."""

    load: Callable[[], tuple[float, float, float]] = os.getloadavg
    cpus: Callable[[], int | None] = os.cpu_count
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.monotonic
    stopping: Callable[[], bool] = lambda: claude_proc.STOP_LATCHED


T = TypeVar("T")


def host_of(a: object) -> Host | None:
    """-> the Host an entry point injected into the run or args A (a.host), else None: nothing is ever waited out."""
    return getattr(a, "host", None)


def only_timeouts(output: str) -> bool:
    """True when OUTPUT, a red script step's text, says a run hit its time limit and names no other red command.
    An unknown form, or a report cut so that a red command is missing, is False: a real red is reported at once."""
    if any(re.search(pattern, output) for pattern in OVERLOAD_OUTPUT_RES):
        return True
    count, line = re.search(OVERLOAD_REPORT_COUNT_RE, output), re.search(OVERLOAD_LINE_RED_RE, output)
    if count and (not line or count.start() < line.start()):
        reds = list(re.finditer(OVERLOAD_REPORT_RED_RE, output))
        timeout = re.compile(OVERLOAD_REPORT_TIMEOUT_RE)
        return 0 < len(reds) == int(count[2]) - int(count[1]) and all(timeout.match(output, red.end()) for red in reds)
    return bool(line and re.search(OVERLOAD_LINE_TIMEOUT_RE, line[0]))


def overloaded(host: Host) -> bool:
    """True when the 5-minute load average is above OVERLOAD_LOAD_PER_CPU per CPU."""
    return host.load()[1] > OVERLOAD_LOAD_PER_CPU * (host.cpus() or 1)


def with_waits(attempt: Callable[[], T], is_timeout: Callable[[T], bool], host: Host | None) -> tuple[T, bool]:
    """Run ATTEMPT; while its result is a timeout (IS_TIMEOUT) on an overloaded host, wait and rerun, once per OVERLOAD_WAITS_S entry.
    No HOST (no entry point injected one): one run, no wait.
    A driver stop ends the wait with no further run. -> (last result, gave up: still an overload timeout after every wait)."""
    result = attempt()
    if host is None:
        return result, False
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
