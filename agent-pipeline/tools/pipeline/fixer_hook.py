"""Pause hook of the auto-fixer: when the driver exits blocked with open asks, run one fixer session, then relaunch the driver.

Everything the loop touches is injected (driver, fixer, ask reader, metrics recorder), so the loop never runs the driver and the fixer at the same time and tests stub both.
"""

import os
import time
from collections.abc import Callable, Sequence
from typing import NamedTuple

from pipeline import claude, fixer_metrics
from pipeline import session as session_mod
from pipeline.cli_wave_ask import known_steps, open_asks
from pipeline.configuration import (
    BLOCKED_FILE,
    BLOCKED_PHASE_HEADER,
    EXIT_BLOCKED,
    FEATURE_OPT,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_PARTIAL,
    FIX_REPORT_NAME,
    FIX_RUN_FAILED,
    FIXER,
    FIXER_ENABLED_KEY,
    FIXER_FALLBACK_ASK,
    FIXER_KEY,
    FIXER_MAX_RUNS_KEY,
    FIXER_PROMPT,
    FIXES_DIR,
    MOVED_ASK,
    PHASES_DIR,
    RUN_MODE,
    STAGE_OPT,
    USAGE_TOKEN_KEYS,
    WORK_DIR,
    project,
)
from pipeline.fixer_report import FixHeader, parse_header
from pipeline.pipeline_moved import MOVED_LINE

RunDriver = Callable[[], int]
RunFixer = Callable[[str, list[str], list[str]], dict | None]  # returns the session usage dict, None when none is reported
ReadAsks = Callable[[str], Sequence[str]]
Record = Callable[[str, list[str], float, float, str, dict | None], None]  # the last arg: the fixer session usage (RunFixer)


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


def blocked_dir(stage: str) -> str:
    """The folder whose BLOCKED.md the fixer reads: the phase folder the feature block file of STAGE names, else STAGE.

    The feature block file names a phase when its first line is BLOCKED_PHASE_HEADER for an existing phase folder under PHASES_DIR.
    """
    try:
        with open(os.path.join(stage, BLOCKED_FILE), encoding="utf-8") as fh:
            first = fh.readline().rstrip("\r\n")
    except OSError:
        return stage
    phases = os.path.join(stage, PHASES_DIR)
    try:
        names = sorted(os.listdir(phases))
    except OSError:
        return stage
    for name in names:
        if first == BLOCKED_PHASE_HEADER.format(phase=name) and os.path.isdir(os.path.join(phases, name)):
            return os.path.join(phases, name)
    return stage


def supervise(
    stage: str,
    run_driver: RunDriver,
    run_fixer: RunFixer,
    read_asks: ReadAsks,
    settings: FixerSettings,
    record: Record,
) -> int:
    """Run the driver; on a block with open asks run one fixer session and relaunch the driver. Returns the last exit code.

    The loop stops and returns the blocked code when the driver exits with another code or the stage has no open asks,
    when an ask has used max_runs fixer runs, or when a run ends needs-lead or failed. The asks left open then go to the lead with their reports.
    """
    runs: dict[tuple[str, str], int] = {}  # fixer runs per (block folder, ask id)
    while True:
        code = run_driver()
        if code != EXIT_BLOCKED or not settings.enabled:
            return code
        folder = blocked_dir(stage)
        asks = list(read_asks(folder))
        if not asks:
            return code
        if any(runs.get((folder, ask), 0) >= settings.max_runs for ask in asks):
            return code
        if asks == [MOVED_ASK]:
            runs[(folder, MOVED_ASK)] = runs.get((folder, MOVED_ASK), 0) + 1
            continue  # a moved pipeline is relaunched as is: no fixer run, no fix report
        reports = [report_path(folder, ask) for ask in asks]
        start = time.time()
        usage = run_fixer(folder, asks, reports)
        status = _run_status(reports)
        record(folder, asks, start, time.time(), status, usage)
        for ask in asks:
            runs[(folder, ask)] = runs.get((folder, ask), 0) + 1
        if status in (FIX_RUN_FAILED, FIX_NEEDS_LEAD):
            return code


def read_open_asks(stage: str) -> list[str]:
    """The open asks of a paused stage: the step of each BLOCKED.md line whose step the stage knows, in order, each once.

    [] when there is no BLOCKED.md or it is blank. Text with no known step gives [FIXER_FALLBACK_ASK], so the fixer still runs once.
    """
    try:
        with open(os.path.join(stage, BLOCKED_FILE), encoding="utf-8") as fh:
            msg = fh.read()
    except OSError:
        return []
    if not msg.strip():
        return []
    if any(line.startswith(MOVED_LINE) for line in msg.splitlines()):
        return [MOVED_ASK]
    known = known_steps(stage)
    steps = list(dict.fromkeys(step for step, _cause, _line, _count in open_asks(msg, known) if step in known))
    return steps or [FIXER_FALLBACK_ASK]


def run_fixer_in(cwd: str) -> RunFixer:
    """The fixer runner of the working directory CWD: one session there on the open asks; the agent writes one fix report per ask (see report_path). -> the session usage dict."""

    def run(stage: str, asks: list[str], reports: list[str]) -> dict | None:
        prompt = FIXER_PROMPT.format(asks=", ".join(asks), reports=", ".join(reports))
        return session_mod.session(claude.claude_args(FIXER, None, None, prompt, cwd), cwd, None)

    return run


def run_fixer(stage: str, asks: list[str], reports: list[str]) -> dict | None:
    """Run one fixer session in the working directory on the open asks (run_fixer_in of os.getcwd()). -> the session usage dict."""
    return run_fixer_in(os.getcwd())(stage, asks, reports)


def record_to_stage(stage: str, asks: list[str], start: float, end: float, status: str, usage: dict | None) -> None:
    """Write one fixer_run metrics row for the run on ASKS to the stage's metrics log; tokens and cost come from USAGE (null when None)."""
    tokens = None if usage is None else sum(usage.get(k, 0) for k in USAGE_TOKEN_KEYS)
    cost = None if usage is None else usage.get("cost_usd")
    fixer_metrics.record_run(stage, ask_ids=asks, start=start, end=end, status=status, tokens=tokens, cost_usd=cost)


def stage_of(args) -> str | None:
    """The stage or feature name the wave args name: `run NAME`, `run --stage S` or `feature --feature F`. None when none is named."""
    for opt in (STAGE_OPT, FEATURE_OPT):
        if opt in args and args.index(opt) + 1 < len(args):
            return args[args.index(opt) + 1]
    if len(args) > 1 and args[0] == RUN_MODE and not args[1].startswith("-"):
        return args[1]
    return None


def stage_dir_of(name: str) -> str:
    """The state folder of a stage or feature name, relative to the working directory."""
    return os.path.join(WORK_DIR, name)


def fixer_settings(workspace: str, enabled_by_flag: bool) -> FixerSettings:
    """The `fixer` project setting of WORKSPACE; ENABLED_BY_FLAG False (the --no-fixer option) switches the hook off whatever the setting says."""
    cfg = project(workspace)[FIXER_KEY]
    return FixerSettings(enabled=enabled_by_flag and bool(cfg[FIXER_ENABLED_KEY]), max_runs=int(cfg[FIXER_MAX_RUNS_KEY]))
