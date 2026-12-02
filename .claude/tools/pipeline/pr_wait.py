"""The poll loop of the PR waits: a timed read that logs each attempt and judges pauses, and the queued-run check. No import from pr_ops."""

import sys
import time

from .configuration import CI_POLL_MARGIN_S, CI_POLL_S


class SystemClock:
    """The real clock of the merge wait; a test passes a fake with the same two methods, monotonic() and sleep(seconds)."""

    @staticmethod
    def monotonic() -> float:
        return time.monotonic()

    @staticmethod
    def sleep(seconds) -> None:
        time.sleep(seconds)


def _say(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def _poll(read, limit, clock=SystemClock, what="poll"):
    """-> the first value of read() that is not None, reading every CI_POLL_S; None once `limit` seconds have passed. Each read logs one line: attempt, state, elapsed."""
    start = clock.monotonic()
    deadline = start + limit
    attempt = 0
    while True:
        attempt += 1
        got = read()
        now = clock.monotonic()
        _say(f"{what}: attempt {attempt}, state {'pending' if got is None else 'ready'}, elapsed {now - start:.0f}s")
        if got is not None:
            return got
        if now >= deadline:
            return None
        slept_from = clock.monotonic()
        clock.sleep(CI_POLL_S)
        # only the sleep is judged, never the read: a sleep well past CI_POLL_S is a pause (process stopped, usage-limit sleep), not waiting, so its excess moves the deadline
        excess = clock.monotonic() - slept_from - CI_POLL_S
        if excess > CI_POLL_MARGIN_S:
            deadline += excess


def _queued_unstarted(runs):
    """-> names of the workflow runs QUEUED with no start time. Only workflow runs carry `started` (_ci_runs); a check run row has none and is not judged here."""
    return [x["name"] for x in runs if x["status"] == "QUEUED" and "started" in x and not x["started"]]
