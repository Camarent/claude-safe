"""Driver sweep of the temp dirs that dead runs leave: qrun TMPDIRs of a dead pid and acceptance temp dirs past their age.

The rules are cleanup's (cleanup.acceptance_dirs, cleanup.qrun_tmp_dirs): this module only decides when they run. `sweeping` wraps a
driver run: it sweeps at start, at exit, and on a stop signal (the handler sweeps, then the process exits)."""

import contextlib
import os
import shutil
import signal
import threading
import time
from collections.abc import Generator, Sequence
from typing import NoReturn

from . import cleanup
from .claude_proc import stop_signals


def sweep(roots: Sequence[str], now: float | None = None) -> list[str]:
    """Remove the leftovers of dead runs under each of ROOTS. -> the removed paths. A root that is not a dir is skipped."""
    now = time.time() if now is None else now
    removed = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for path in [*cleanup.acceptance_dirs(root, now), *cleanup.qrun_tmp_dirs(root, now)]:
            shutil.rmtree(path, ignore_errors=True)
            removed.append(path)
    return removed


def stop_handler(roots: Sequence[str]):
    """-> a signal handler that sweeps ROOTS, then exits with 128 + the signal number (the shell's code for a signal stop)."""

    def stop(signum: int, _frame) -> NoReturn:
        sweep(roots)
        raise SystemExit(128 + signum)

    return stop


@contextlib.contextmanager
def sweeping(roots: Sequence[str]) -> Generator[None]:
    """Sweep ROOTS on entry and on exit; in the main thread also on each stop signal (claude_proc.stop_signals). Handlers are restored on exit."""
    sweep(roots)
    if threading.current_thread() is not threading.main_thread():
        try:
            yield
        finally:
            sweep(roots)
        return
    handler = stop_handler(roots)
    old = {sig: signal.signal(sig, handler) for sig in stop_signals(os.getpid())}
    try:
        yield
    finally:
        for sig, previous in old.items():
            signal.signal(sig, previous)
        sweep(roots)
