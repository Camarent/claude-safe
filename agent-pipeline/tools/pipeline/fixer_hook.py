"""Pause hook of the auto-fixer: when the driver exits blocked with open asks, run one fixer session, then relaunch the driver.

Everything the loop touches is injected (driver, fixer, ask reader, metrics recorder), so the loop never runs the driver and the fixer at the same time and tests stub both.
"""

import hashlib
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from pipeline import claude, fixer_metrics
from pipeline import session as session_mod
from pipeline.ask_cause import not_for_fixer
from pipeline.cli_wave_ask import known_steps, open_asks
from pipeline.configuration import (
    AGENT_RETRY_KEY,
    BATCH_KEY_PREFIX,
    BLOCKED_FILE,
    BLOCKED_PHASE_HEADER,
    DONE,
    DRIVER_RESTART_LIMIT_TEXT,
    DRIVER_RESTART_LINE,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    EXIT_BLOCKED,
    EXIT_CODES,
    EXIT_NO_RESTART,
    FEATURE_OPT,
    FIX_FIXED,
    FIX_GATE_KEY_STEP_PREFIX,
    FIX_LEFT_OPEN,
    FIX_PARTIAL,
    FIX_RUN_FAILED,
    FIXER,
    FIXER_ARTIFACT_PROMPT,
    FIXER_ENABLED_KEY,
    FIXER_EXTRA_BRIEF,
    FIXER_EXTRA_LIMIT_LINE,
    FIXER_FALLBACK_ASK,
    FIXER_KEY,
    FIXER_MAX_EXTRA_DEFAULT,
    FIXER_MAX_EXTRA_KEY,
    FIXER_MAX_RESTARTS_DEFAULT,
    FIXER_MAX_RESTARTS_KEY,
    FIXER_MAX_RUNS_KEY,
    FIXER_PROMPT,
    FIXER_REASON_LAST_RUN,
    FIXER_REASON_MAX_RUNS,
    FIXER_REASON_REPORT,
    FIXER_REASON_SEP,
    FIXER_RETRY_FAILED_LINE,
    FIXER_RETRY_NOTE,
    FIXER_RETRY_NOTE_PREFIX,
    FIXER_RETRY_REFUSED_NOTE,
    FIXER_SKIP_ALL_LINE,
    FIXER_SKIP_SOME_LINE,
    GATE_ARTIFACT_DIR,
    MERGE_BATCH_STEP_PREFIX,
    MERGE_KEY_STEP_PREFIX,
    ORCH_LOG,
    PASS,
    PHASES_DIR,
    RUN_MODE,
    STAGE_OPT,
    USAGE_TOKEN_KEYS,
    WORK_DIR,
    project,
)
from pipeline.configuration.exam_batches import EXAM_SIDE_PREFIX
from pipeline.exam_again import shown_states
from pipeline.fixer_report import note_partial, report_root_cause
from pipeline.fixer_run_status import read_header, report_path, run_status
from pipeline.plan_files import plan_digest, task_digests
from pipeline.report_input import reports_env
from pipeline.supervise_ports import NO_HOOKS, SuperviseHooks
from pipeline.util import read_jsonl

RunDriver = Callable[[], int]
RunFixer = Callable[
    [str, list[str], list[str], str], dict | None
]  # (stage, asks, reports, brief): the brief is "" or the extra-attempt text; returns the session usage dict, None when none is reported
ReadAsks = Callable[[str], Sequence[str]]
Record = Callable[
    [str, list[str], float, float, str, dict | None, str, bool], None
]  # the usage: the fixer session usage (RunFixer); then the block digest; the last: True for an extra attempt
RetryStep = Callable[
    [str, str, str], tuple[bool, str]
]  # (folder, ask id, note) -> (True, "") when the retry event was written, else (False, orch's reason) (fixer_retry.retry_step_in)


class OpenReport(NamedTuple):
    """A fix report that gives its ask back to a person."""

    ask: str
    path: str
    status: str  # one of FIX_LEFT_OPEN


class FixerSettings(NamedTuple):
    enabled: bool  # false: the driver exits blocked as before and no fixer runs
    max_runs: int  # fixer runs per ask id before the lead is asked
    retry_step: RetryStep | None = None  # writes the retry of a fixed ask when its session did not; None: no retry is written
    max_restarts: int = 0  # relaunches of a crashed driver per block folder since the newest lead retry; 0: a crash stops the run blocked
    max_extra_attempts: int = 0  # fixer sessions with another approach after a failed run, per block folder since the newest lead retry; 0: none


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


def block_digest(folder: str) -> str:
    """The sha256 hex digest of the BLOCKED.md text of FOLDER. A missing file digests as empty text."""
    try:
        with open(os.path.join(folder, BLOCKED_FILE), "rb") as fh:
            text = fh.read()
    except OSError:
        text = b""
    return hashlib.sha256(text).hexdigest()


def _report_status(path: str) -> str | None:
    """The status word of a fix report header, or None when the report is missing or has no valid header."""
    header = read_header(path)
    return None if header is None else header.status


def retry_times(folder: str) -> dict[str, float]:
    """The newest lead retry of each ask in the orch log of FOLDER: ask id -> the event time t (epoch seconds). {} when the log has none.
    A retry written by the fixer hook or by an agent session (AGENT_RETRY_KEY) is no lead retry: it never resets the run cap."""
    times: dict[str, float] = {}
    for ev in read_jsonl(os.path.join(folder, ORCH_LOG)):
        if (
            ev.get("ev") == EV_RETRY
            and ev.get("t") is not None
            and not str(ev.get("note") or "").startswith(FIXER_RETRY_NOTE_PREFIX)
            and not ev.get(AGENT_RETRY_KEY)
        ):
            times[ev["task"]] = max(times.get(ev["task"], 0.0), ev["t"])
    return times


def no_fixer_reasons(
    runs: Sequence[dict],
    asks: Sequence[str],
    digest: str,
    max_runs: int,
    report_status: dict[str, str | None],
    retried_at: Mapping[str, float],
) -> dict[str, str]:
    """Why no fixer session may start on each ask that gets none: ask id -> reason. An ask not in the result may run.

    RUNS: the stored fixer_run rows of the block folder, oldest first. An ask that used max_runs runs gets no session.
    An ask whose last run ended needs-lead, needs-owner or failed on the same block text (DIGEST) gets no session, and so does an ask
    whose fix report still gives it back (FIX_LEFT_OPEN) on that text (REPORT_STATUS: ask id -> the status word of its report now).
    A changed block text gets a session.
    RETRIED_AT: ask id -> the time of its newest lead retry (see retry_times). Runs that ended before that time do not count
    for the ask: a retry starts the ask over.
    """
    reasons: dict[str, str] = {}
    for ask in asks:
        since = retried_at.get(ask)
        own = [r for r in runs if ask in r.get("ask_ids", []) and (since is None or r["end"] >= since)]
        if len(own) >= max_runs:
            reasons[ask] = FIXER_REASON_MAX_RUNS.format(ask=ask, max_runs=max_runs)
        elif own and own[-1].get("block_digest") == digest:
            if own[-1].get("status") in (*FIX_LEFT_OPEN, FIX_RUN_FAILED):
                reasons[ask] = FIXER_REASON_LAST_RUN.format(ask=ask, status=own[-1]["status"])
            elif (status := report_status.get(ask)) in FIX_LEFT_OPEN:
                reasons[ask] = FIXER_REASON_REPORT.format(ask=ask, status=status)
    return reasons


def is_crash(code: int) -> bool:
    """True when the driver died by a signal (a negative Popen code) or exited with a code EXIT_CODES does not name (an uncaught error).
    A usage error and a stop by an interrupt or terminate signal (EXIT_NO_RESTART) are no crash: a relaunch repeats the first and undoes the second."""
    return code not in EXIT_CODES and code not in EXIT_NO_RESTART


def _since_lead_retry(folder: str) -> float | None:
    """The time of the newest lead retry in the orch log of FOLDER (retry_times); None when there is none."""
    return max(retry_times(folder).values(), default=None)


def _restart_count(folder: str) -> int:
    """The driver relaunches stored in the block folder since its newest lead retry; all of them when there is none."""
    since = _since_lead_retry(folder)
    return sum(1 for row in fixer_metrics.read_restarts(folder) if since is None or row["t"] >= since)


def _extra_attempts_left(folder: str, limit: int) -> int:
    """The extra fixer attempts of LIMIT the block folder still has: the extra rows since its newest lead retry are counted, so a relaunch does not reset them."""
    return limit - fixer_metrics.extra_attempts(folder, _since_lead_retry(folder))


def _keep_restart_block(folder: str, code: int, restarts: int) -> None:
    """Stop a crashed driver at its restart limit: write the restart text to BLOCKED.md of FOLDER unless the file exists, and say it on stderr."""
    text = DRIVER_RESTART_LIMIT_TEXT.format(code=code, restarts=restarts)
    path = os.path.join(folder, BLOCKED_FILE)
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    sys.stderr.write(text + "\n")


def supervise(
    stage: str,
    work_dir: str,
    run_driver: RunDriver,
    run_fixer: RunFixer,
    read_asks: ReadAsks,
    settings: FixerSettings,
    record: Record,
    hooks: SuperviseHooks = NO_HOOKS,
) -> int:
    """Run the driver; on a block with open asks run one fixer session and relaunch the driver. Returns the last exit code.

    The run history comes from the fixer_run rows stored in the block folder, so a relaunched driver sees the runs of an earlier one.
    A crashed driver (is_crash) is relaunched while the driver_restart rows of its block folder since the newest lead retry are under
    settings.max_restarts; at the limit the block text is written and the last code returned. With the fixer disabled (settings.enabled
    False) a crash is returned at once, as before. STOPPED() True (a signal the parent forwarded to the driver) never restarts it.
    An ask that no_fixer_reasons gives a reason gets no session, nor does one whose cause is no pipeline fault (ask_cause.not_for_fixer: a red
    test, a finding, a failed review); one stderr line names the reasons; the other asks run.
    The loop stops and returns the blocked code when the driver exits with another code or the stage has no open asks,
    when every ask has a reason, or when a run ends needs-lead, needs-owner or failed after its extra attempts.
    A run that ends failed gets extra sessions with another approach while the block has extra attempts left
    (settings.max_extra_attempts); a run that gives an ask back (FIX_LEFT_OPEN) gets none.
    A run that raises or is interrupted is recorded as failed, then the exception goes on.
    """
    while True:
        code = run_driver()
        if settings.enabled and is_crash(code) and not hooks.stopped():
            folder = blocked_dir(stage)
            restarts = _restart_count(folder)
            if restarts >= settings.max_restarts:
                _keep_restart_block(folder, code, restarts)
                hooks.notify()
                return code
            fixer_metrics.record_restart(folder, code=code, t=time.time())
            sys.stderr.write(DRIVER_RESTART_LINE.format(code=code, restarts=restarts + 1, limit=settings.max_restarts) + "\n")
            continue
        if code != EXIT_BLOCKED or not settings.enabled:
            return code
        folder = blocked_dir(stage)
        asks = list(read_asks(folder))
        if not asks:
            hooks.notify()
            return code
        digest = block_digest(folder)
        report_status = {ask: _report_status(report_path(folder, ask)) for ask in asks}
        reasons = no_fixer_reasons(fixer_metrics.read_runs(folder), asks, digest, settings.max_runs, report_status, retry_times(folder))
        reasons |= not_for_fixer(folder, asks)
        runnable = [ask for ask in asks if ask not in reasons]
        _say_skips(asks, runnable, reasons)
        if not runnable:
            hooks.notify()
            return code
        status = _run_fixer_attempts(folder, runnable, digest, run_fixer, record, work_dir, settings)
        if status in (FIX_RUN_FAILED, *FIX_LEFT_OPEN):
            hooks.notify()
            return code


def _say_skips(asks: Sequence[str], runnable: Sequence[str], reasons: dict[str, str]) -> None:
    """Write one stderr line with the reasons of the asks that get no fixer session; nothing when none is skipped."""
    if not reasons:
        return
    joined = FIXER_REASON_SEP.join(reasons[ask] for ask in asks if ask in reasons)
    sys.stderr.write((FIXER_SKIP_SOME_LINE if runnable else FIXER_SKIP_ALL_LINE).format(reason=joined) + "\n")


def _close_covers(ask: str, closed: set) -> bool:
    """True when a DONE report in CLOSED closes ASK: a merge step by its own report, a fix-gate step (fix-gate-b<k>) by the merge-b<k> report (close_batch)."""
    if ask.startswith(MERGE_BATCH_STEP_PREFIX):
        return ask in closed
    m = re.match(rf"{FIX_GATE_KEY_STEP_PREFIX}({BATCH_KEY_PREFIX}\d+)", ask)
    return m is not None and f"{MERGE_KEY_STEP_PREFIX}{m[1]}" in closed


def _missing_retries(folder: str, asks: Sequence[str], since: float) -> list[str]:
    """The asks of ASKS (the fallback ask excepted) with no retry or skip event of time >= SINCE in the orch log of FOLDER.

    A merge ask (id starting with MERGE_BATCH_STEP_PREFIX) also counts as answered by a DONE report event of time >= SINCE for it,
    and a fix-gate ask (fix-gate-b<k>...) by the DONE report of its merge step: a retry written after --close-batch would forget the close record.
    """
    evs = read_jsonl(os.path.join(folder, ORCH_LOG))
    answered = {ev.get("task") for ev in evs if ev.get("ev") in (EV_RETRY, EV_SKIP) and ev.get("t") is not None and ev["t"] >= since}
    closed = {ev.get("task") for ev in evs if ev.get("ev") == EV_REPORT and ev.get("verdict") == DONE and ev.get("t") is not None and ev["t"] >= since}
    return [ask for ask in asks if ask != FIXER_FALLBACK_ASK and ask not in answered and not _close_covers(ask, closed)]


def _write_missing_retries(folder: str, asks: Sequence[str], since: float, retry_step: RetryStep, work_dir: str) -> list[tuple[str, str]]:
    """Write a retry, through RETRY_STEP, for each ask of ASKS that has none since SINCE; -> (ask, reason) for each refused retry.

    The refused ask's fix report gets a note line with orch's reason, so the next fixer session sees why.
    The note names the fix report relative to WORK_DIR: orch retry refuses a note whose path is absolute.
    """
    refused: list[tuple[str, str]] = []
    for ask in _missing_retries(folder, asks, since):
        path = report_path(folder, ask)
        written, reason = retry_step(folder, ask, FIXER_RETRY_NOTE.format(report=os.path.relpath(path, work_dir)))
        if written:
            continue
        note_partial(path, FIXER_RETRY_REFUSED_NOTE.format(reason=reason))
        refused.append((ask, reason))
    return refused


def _run_fixer_attempts(folder: str, runnable: list[str], digest: str, run_fixer: RunFixer, record: Record, work_dir: str, settings: FixerSettings) -> str:
    """One fixer session on RUNNABLE, then extra sessions while the last run ends failed and extra attempts are left; -> the status of the last run.

    A run that gives an ask back (FIX_LEFT_OPEN) gets no extra session. Each extra session gets FIXER_EXTRA_BRIEF: it names the fix reports of the earlier run and orders another approach.
    A last failed run still failed at the limit says so on one stderr line (FIXER_EXTRA_LIMIT_LINE): the run's notification, the blocked exit goes back to the lead.
    """
    status = _run_fixer_once(folder, runnable, digest, run_fixer, record, work_dir, settings)
    while status == FIX_RUN_FAILED and _extra_attempts_left(folder, settings.max_extra_attempts) > 0:
        reports = ", ".join(report_path(folder, ask) for ask in runnable)
        brief = FIXER_EXTRA_BRIEF.format(status=status, reports=reports)
        status = _run_fixer_once(folder, runnable, digest, run_fixer, record, work_dir, settings, brief=brief)
    if status == FIX_RUN_FAILED:
        used = settings.max_extra_attempts - _extra_attempts_left(folder, settings.max_extra_attempts)
        sys.stderr.write(FIXER_EXTRA_LIMIT_LINE.format(status=status, used=used, limit=settings.max_extra_attempts) + "\n")
    return status


def _run_fixer_once(
    folder: str,
    runnable: list[str],
    digest: str,
    run_fixer: RunFixer,
    record: Record,
    work_dir: str,
    settings: FixerSettings,
    brief: str = "",
) -> str:
    """Run one fixer session on RUNNABLE and record it; -> the status of the run. A run that raises is recorded as failed first.

    BRIEF is the extra text of an extra attempt; a run with a brief is marked extra in its fixer_run row. A fixed run gets a retry event from RETRY_STEP for each ask the session left with no retry or skip; a refused one makes the run partial.
    """
    reports = [report_path(folder, ask) for ask in runnable]

    def run() -> dict | None:
        return run_fixer(folder, runnable, reports, brief)

    def status_of(_usage: dict | None, start: float) -> str:
        status = run_status(reports, work_dir)
        if status == FIX_FIXED and settings.retry_step is not None:
            refused = _write_missing_retries(folder, runnable, start, settings.retry_step, work_dir)
            if refused:
                reasons = "; ".join(dict.fromkeys(reason for _ask, reason in refused))
                sys.stderr.write(FIXER_RETRY_FAILED_LINE.format(asks=", ".join(ask for ask, _reason in refused), reason=reasons) + "\n")
                status = FIX_PARTIAL
        return status

    def record_row(status: str, usage: dict | None, start: float, end: float) -> None:
        record(folder, runnable, start, end, status, usage, digest, bool(brief))

    status, _usage = fixer_metrics.recorded_session(run, record_row, status_of)
    return status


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
    known = known_steps(stage)
    steps = list(dict.fromkeys(step for step, _cause, _line, _count in open_asks(msg, known) if step in known))
    return steps or [FIXER_FALLBACK_ASK]


def current_reports(folder: str) -> list[tuple[str, str]]:
    """-> (ask, path) of the fix report of each open ask of the block folder FOLDER, in order.

    An ask the lead retried (retry_times) starts over: its report counts only when it is newer than the retry. A missing report is left out.
    """
    retried = retry_times(folder)
    pairs = [(ask, report_path(folder, ask)) for ask in read_open_asks(folder)]
    return [(ask, path) for ask, path in pairs if os.path.isfile(path) and (ask not in retried or os.path.getmtime(path) > retried[ask])]


def left_open(folder: str) -> list[OpenReport]:
    """The current fix reports of the block folder FOLDER that give their ask back (FIX_LEFT_OPEN), in order."""
    found = []
    for ask, path in current_reports(folder):
        status = _report_status(path)
        if status is not None and status in FIX_LEFT_OPEN:
            found.append(OpenReport(ask, path, status))
    return found


def block_state(folder: str) -> tuple | None:
    """-> what a session can change about the block of FOLDER: its text, the retry and skip events and the DONE and PASS reports of its stage log, what the
    reruns of the proof scripts showed (a step beside the examiners' looks says DONE whatever they show), its TASKS.md and task files, and the
    current fix reports that say fixed. The same value after a session means that a new driver run stops on the same block.
    None when the block names no open ask: nothing tells."""
    if not read_open_asks(folder):
        return None
    events = read_jsonl(os.path.join(folder, ORCH_LOG))
    done = [ev for ev in events if ev.get("ev") == EV_REPORT and ev.get("verdict") in (DONE, PASS) and not str(ev.get("task")).startswith(EXAM_SIDE_PREFIX)]
    acts = len(done) + sum(1 for ev in events if ev.get("ev") in (EV_RETRY, EV_SKIP))
    fixed = tuple((ask, os.path.getmtime(path)) for ask, path in current_reports(folder) if _report_status(path) == FIX_FIXED)
    return block_digest(folder), acts, shown_states(folder), plan_digest(folder), task_digests(folder), fixed


def root_causes(folder: str) -> str:
    """-> what became of the root cause of each open ask of the block folder FOLDER, as its current fix report says it; "" when none does."""
    found = [(ask, report_root_cause(Path(path).read_text(encoding="utf-8", errors="replace"))) for ask, path in current_reports(folder)]
    return "; ".join(f"{ask}: {value}" for ask, value in found if value)


def _artifact_folder(cwd: str, stage: str) -> str:
    """-> the absolute gate-artifacts folder of STAGE below CWD when it exists and holds files, else ""."""
    folder = os.path.abspath(os.path.join(cwd, WORK_DIR, stage, GATE_ARTIFACT_DIR))
    return folder if os.path.isdir(folder) and os.listdir(folder) else ""


def run_fixer_in(cwd: str) -> RunFixer:
    """The fixer runner of the working directory CWD: one session there on the open asks; the agent writes one fix report per ask (see report_path). The prompt names the stage's gate-artifacts folder when it holds files, and appends BRIEF when it is not empty. -> the session usage dict."""

    def run(stage: str, asks: list[str], reports: list[str], brief: str = "") -> dict | None:
        prompt = FIXER_PROMPT.format(asks=", ".join(asks), reports=", ".join(reports))
        folder = _artifact_folder(cwd, stage)
        if folder:
            prompt += " " + FIXER_ARTIFACT_PROMPT.format(folder=folder)
        if brief:
            prompt += " " + brief
        return session_mod.session(claude.claude_args(FIXER, None, None, prompt, cwd), cwd, None, env_extra=reports_env(reports))

    return run


def record_to_stage(stage: str, asks: list[str], start: float, end: float, status: str, usage: dict | None, digest: str, extra: bool) -> None:
    """Write one fixer_run metrics row for the run on ASKS to the stage's metrics log; tokens and cost come from USAGE (null when None).

    DIGEST is the block_digest of the block text the run started on. EXTRA marks an extra attempt (fixer_metrics.extra_attempts).
    """
    tokens = None if usage is None else sum(usage.get(k, 0) for k in USAGE_TOKEN_KEYS)
    cost = None if usage is None else usage.get("cost_usd")
    fixer_metrics.record_run(stage, ask_ids=asks, start=start, end=end, status=status, spent=(tokens, cost), block_digest=digest, extra=extra)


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
    return FixerSettings(
        enabled=enabled_by_flag and bool(cfg[FIXER_ENABLED_KEY]),
        max_runs=int(cfg[FIXER_MAX_RUNS_KEY]),
        max_restarts=int(cfg.get(FIXER_MAX_RESTARTS_KEY, FIXER_MAX_RESTARTS_DEFAULT)),
        max_extra_attempts=int(cfg.get(FIXER_MAX_EXTRA_KEY, FIXER_MAX_EXTRA_DEFAULT)),
    )
