"""Wait out a test or gate timeout of an overloaded host: the run is repeated once the load is low again, at the latest after the
OVERLOAD_WAITS_S wait, so no fixer run and no retry session pays for it. A timeout on a host that is not
loaded is a hung or slow test and is never waited on."""

import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from . import claude_proc, gitx
from .configuration import (
    OVERLOAD_LINE_RED_RE,
    OVERLOAD_LINE_TIMEOUT_RE,
    OVERLOAD_LOAD_PER_CPU,
    OVERLOAD_OUTPUT_RES,
    OVERLOAD_POLL_S,
    OVERLOAD_REPORT_COUNT_RE,
    OVERLOAD_REPORT_RED_RE,
    OVERLOAD_REPORT_TIMEOUT_RE,
    OVERLOAD_TIME_FORMAT,
    TOOLS_DIR,
    tool_setting,
)


def _tools_unmerged() -> float | None:
    """The wall time the present merge began when git lists an unmerged file under the tools dir, else None (also for tools in no git checkout).
    Git writes AUTO_MERGE when a merge stops on a conflict; without that file the start is unknown (0.0): the cap is over, so nothing waits."""
    if not gitx.try_text(TOOLS_DIR, "ls-files", "--unmerged", "--", ".").strip():
        return None
    try:
        return os.path.getmtime(os.path.join(TOOLS_DIR, gitx.try_text(TOOLS_DIR, "rev-parse", "--git-path", "AUTO_MERGE").strip()))
    except OSError:
        return 0.0


@dataclass(frozen=True, slots=True)
class Host:
    """What the wait reads from the host: load averages, CPU count, clock, sleep, the driver's stop flag, the wall clock
    and the wall time a hand merge that still holds a tools file began, None without one (merge_settle)."""

    load: Callable[[], tuple[float, float, float]] = os.getloadavg
    cpus: Callable[[], int | None] = os.cpu_count
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.monotonic
    stopping: Callable[[], bool] = lambda: claude_proc.STOP_LATCHED
    wall: Callable[[], float] = time.time
    unmerged: Callable[[], float | None] = _tools_unmerged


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
    """True when the 5-minute load average is above the load limit."""
    return host.load()[1] > _load_limit(host)


def _load_limit(host: Host) -> float:
    return OVERLOAD_LOAD_PER_CPU * (host.cpus() or 1)


def _calm(host: Host) -> bool:
    """True when the 1-minute and the 5-minute load average are both at or under the limit: a dip of one of them is not the end of the overload."""
    return max(host.load()[:2]) <= _load_limit(host)


def with_waits(attempt: Callable[[], T], is_timeout: Callable[[T], bool], host: Host | None, workspace: str | None = None) -> tuple[T, bool]:
    """Run ATTEMPT; while its result is a timeout (IS_TIMEOUT) on an overloaded host, wait and rerun, once per entry of the OVERLOAD_WAITS_S tool setting of
    the project WORKSPACE (the driver's --dir).
    A wait ends early when the load is low again; the log says why it waits, until when, and when it ended early.
    No HOST (no entry point injected one): one run, no wait.
    A driver stop ends the wait with no further run. -> (last result, gave up: still an overload timeout after every wait)."""
    result = attempt()
    if host is None:
        return result, False
    for wait in tool_setting("OVERLOAD_WAITS_S", workspace):
        if not (is_timeout(result) and overloaded(host)):
            return result, False
        until = time.strftime(OVERLOAD_TIME_FORMAT, time.localtime(host.wall() + wait))
        _log(
            f"wave: timeout on an overloaded host (5-minute load {host.load()[1]:.1f}, limit {_load_limit(host):.1f}): "
            f"rerun when the load is low again, at {until} at the latest ({wait / 60:.0f} min)"
        )
        _sleep(wait, host)
        if host.stopping():
            return result, False
        result = attempt()
    return result, is_timeout(result) and overloaded(host)


def _log(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _sleep(seconds: float, host: Host) -> None:
    """Sleep SECONDS, less when the driver stops or the load is low again."""
    start = host.now()
    end = start + seconds
    while not host.stopping() and (left := end - host.now()) > 0:
        if _calm(host):
            _log(f"wave: load is low again ({host.load()[1]:.1f}) after {(host.now() - start) / 60:.0f} min: rerun now")
            return
        host.sleep(min(left, OVERLOAD_POLL_S))
