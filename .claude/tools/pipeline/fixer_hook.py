"""Pause hook of the auto-fixer: when the driver exits blocked with open asks, run one fixer session, then relaunch the driver.

Everything the loop touches is injected (driver, fixer, ask reader, metrics recorder), so the loop never runs the driver and the fixer at the same time and tests stub both.
"""

import os
import time
from collections.abc import Callable, Sequence
from typing import NamedTuple

from pipeline.configuration import (
    EXIT_BLOCKED,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_PARTIAL,
    FIX_REPORT_NAME,
    FIX_RUN_FAILED,
    FIXES_DIR,
)
from pipeline.fixer_report import FixHeader, parse_header

RunDriver = Callable[[], int]
RunFixer = Callable[[str, list[str], list[str]], None]
ReadAsks = Callable[[str], Sequence[str]]
Record = Callable[[str, list[str], float, float, str], None]


class FixerSettings(NamedTuple):
    enabled: bool  # false: the driver exits blocked as before and no fixer runs
    max_runs: int  # fixer runs per ask id before the lead is asked


def report_path(stage: str, ask_id: str) -> str:
    """The fix report of one open ask: the fix folder of the stage, one file per ask."""
    return os.path.join(stage, FIXES_DIR, FIX_REPORT_NAME.format(ask_id=ask_id))


def _read_header(path: str) -> FixHeader | None:
    """The header of a fix report, or None when the file is missing, unreadable or has no valid header."""
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_header(fh.read())
    except OSError:
        return None


def _run_status(reports: Sequence[str]) -> str:
    """One status for a fixer run: failed when any report has no valid header, else needs-lead, fixed or partial."""
    statuses: list[str] = []
    for path in reports:
        header = _read_header(path)
        if header is None:
            return FIX_RUN_FAILED
        statuses.append(header.status)
    if FIX_NEEDS_LEAD in statuses:
        return FIX_NEEDS_LEAD
    if all(s == FIX_FIXED for s in statuses):
        return FIX_FIXED
    return FIX_PARTIAL


def supervise(
    stage: str,
    run_driver: RunDriver,
    run_fixer: RunFixer,
    read_asks: ReadAsks,
    settings: FixerSettings,
    record: Record,
) -> int:
    """Run the driver; on a block with open asks run one fixer session and relaunch the driver. Returns the last exit code.

    The loop stops and returns the blocked code when an ask returns after a fixer run, when a run ends needs-lead or failed,
    or when an ask has used max_runs fixer runs. The asks left open then go to the lead with their reports.
    """
    runs: dict[str, int] = {}
    fixed: set[str] = set()
    while True:
        code = run_driver()
        if code != EXIT_BLOCKED or not settings.enabled:
            return code
        asks = list(read_asks(stage))
        if not asks:
            return code
        if any(ask in fixed for ask in asks):
            return code
        if any(runs.get(ask, 0) >= settings.max_runs for ask in asks):
            return code
        reports = [report_path(stage, ask) for ask in asks]
        start = time.time()
        run_fixer(stage, asks, reports)
        status = _run_status(reports)
        record(stage, asks, start, time.time(), status)
        for ask in asks:
            runs[ask] = runs.get(ask, 0) + 1
            fixed.add(ask)
        if status in (FIX_RUN_FAILED, FIX_NEEDS_LEAD):
            return code
