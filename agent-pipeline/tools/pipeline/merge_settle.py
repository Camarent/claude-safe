"""Wait out a hand merge in the checkout the pipeline runs from: a tools file with conflict markers breaks each script step that imports it.

The wait runs outside every script limit and ends on a driver stop. MERGE_SETTLE_WAIT_S counts from the start of the merge, so all steps of a run
share one cap per merge."""

import sys
from collections.abc import Callable

from .configuration import CONFLICT_MARKER, MERGE_SETTLE_POLL_S, MERGE_SETTLE_WAIT_S, TOOLS_DIR, VERDICT_PREFIX
from .configuration.event_causes import KIND_MERGE
from .configuration.verdicts import SUCCESS_VERDICTS
from .overload_wait import Host
from .steps_fields import kind_of_task


def settle(host: Host | None, what: str) -> bool:
    """Wait while the tools dir holds an unmerged file, until MERGE_SETTLE_WAIT_S after the merge began; WHAT names the waiter in the log.
    -> True when a merge was on."""
    if host is None or (since := host.unmerged()) is None:
        return False
    if host.wall() >= since + MERGE_SETTLE_WAIT_S:
        return True
    print(f"wave: {what} waits for a hand merge in {TOOLS_DIR} (at most {MERGE_SETTLE_WAIT_S / 60:.0f} min from its start)", file=sys.stderr, flush=True)
    while (since := host.unmerged()) is not None and not host.stopping() and host.wall() < since + MERGE_SETTLE_WAIT_S:
        host.sleep(MERGE_SETTLE_POLL_S)
    return True


def _broken_tools(result: str) -> bool:
    """True when RESULT, a script step's text, shows a crash on a conflict marker in a tools file."""
    return TOOLS_DIR in result and CONFLICT_MARKER in result


def _red(result: str) -> bool:
    return result.split("\n", 1)[0].removeprefix(VERDICT_PREFIX).strip() not in SUCCESS_VERDICTS


def run_settled(run: Callable[[], dict], task: str | None, host: Host | None) -> dict:
    """RUN a script step of step id TASK off a settled tools dir. A red run that a hand merge overlapped runs once more after the merge,
    never while it is still on.
    A merge step is run as it is: the conflict may be its own, and nobody resolves it before the step reports."""
    if host is None or kind_of_task(task) == KIND_MERGE:
        return run()
    settle(host, f"step {task}")
    u = run()
    overlapped = settle(host, f"the report of step {task}") or _broken_tools(u["result"])
    return run() if overlapped and _red(u["result"]) and host.unmerged() is None and not host.stopping() else u
