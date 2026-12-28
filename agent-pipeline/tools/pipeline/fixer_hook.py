"""Pause hook of the auto-fixer: when the driver exits blocked with open asks, run one fixer session, then relaunch the driver.

Everything the loop touches is injected (driver, fixer, ask reader, metrics recorder), so the loop never runs the driver and the fixer at the same time and tests stub both.
"""

import hashlib
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from pipeline import claude, fixer_metrics
from pipeline import session as session_mod
from pipeline.backlog_send import Sender
from pipeline.cli_wave_ask import known_steps, open_asks
from pipeline.configuration import (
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
    FEATURE_OPT,
    FIX_COMMIT_CHECK_FAILED,
    FIX_DECISION_NOTICE,
    FIX_FIXED,
    FIX_GATE_KEY_STEP_PREFIX,
    FIX_NEEDS_LEAD,
    FIX_PARTIAL,
    FIX_REPORT_NAME,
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
    FIXES_DIR,
    GATE_ARTIFACT_DIR,
    MERGE_BATCH_STEP_PREFIX,
    MERGE_KEY_STEP_PREFIX,
    MERGE_STEP_PREFIX,
    ORCH_LOG,
    PHASES_DIR,
    RUN_MODE,
    STAGE_OPT,
    USAGE_TOKEN_KEYS,
    WAVE_KEY_PREFIX,
    WORK_DIR,
    project,
)
from pipeline.fixer_report import FixHeader, parse_header, report_decision, report_files, uncommitted, uncommitted_note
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


class FixerSettings(NamedTuple):
    enabled: bool  # false: the driver exits blocked as before and no fixer runs
    max_runs: int  # fixer runs per ask id before the lead is asked
    retry_step: RetryStep | None = None  # writes the retry of a fixed ask when its session did not; None: no retry is written
    max_restarts: int = 0  # relaunches of a crashed driver per block folder since the newest lead retry; 0: a crash stops the run blocked
    notify: Sender | None = None  # sends the decision lines of each fixer run; None: they go to stderr
    max_extra_attempts: int = 0  # fixer sessions with another approach after a failed or needs-lead run, per block folder since the newest lead retry; 0: none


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


def _run_status(reports: Sequence[str], work_dir: str) -> str:
    """One status for a fixer run: failed when any report has no valid header, needs-lead when one needs the lead, else fixed or partial.

    A run whose reports are all fixed is partial when a file a report names is not committed in WORK_DIR (see _check_commits).
    """
    statuses: list[str] = []
    for path in reports:
        header = _read_header(path)
        if header is None:
            return FIX_RUN_FAILED
        statuses.append(header.status)
    if FIX_NEEDS_LEAD in statuses:
        return FIX_NEEDS_LEAD
    if not all(s == FIX_FIXED for s in statuses):
        return FIX_PARTIAL
    return _check_commits(reports, work_dir)


def _check_commits(reports: Sequence[str], work_dir: str) -> str:
    """FIX_FIXED when every file the reports name is committed in WORK_DIR, else FIX_PARTIAL.

    Each report with an uncommitted file gets a note line appended, so the next fixer session sees it; one stderr line names the files.
    """
    missing: list[str] = []
    for path in reports:
        with open(path, encoding="utf-8") as fh:
            files = report_files(fh.read())
        try:
            gone = uncommitted(files, Path(work_dir)) if files else []
        except (subprocess.CalledProcessError, OSError) as err:
            sys.stderr.write(FIX_COMMIT_CHECK_FAILED.format(work_dir=work_dir, error=err) + "\n")
            return FIX_PARTIAL
        if not gone:
            continue
        missing.extend(gone)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(uncommitted_note(gone) + "\n")
    if not missing:
        return FIX_FIXED
    sys.stderr.write(uncommitted_note(list(dict.fromkeys(missing))) + "\n")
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
    header = _read_header(path)
    return None if header is None else header.status


def retry_times(folder: str) -> dict[str, float]:
    """The newest lead retry of each ask in the orch log of FOLDER: ask id -> the event time t (epoch seconds). {} when the log has none."""
    times: dict[str, float] = {}
    for ev in read_jsonl(os.path.join(folder, ORCH_LOG)):
        if ev.get("ev") == EV_RETRY and ev.get("t") is not None and not str(ev.get("note") or "").startswith(FIXER_RETRY_NOTE_PREFIX):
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
    An ask whose last run ended needs-lead or failed on the same block text (DIGEST) gets no session, and so does an ask
    whose fix report still says needs-lead on that text (REPORT_STATUS: ask id -> the status word of its report now).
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
            if own[-1].get("status") in (FIX_NEEDS_LEAD, FIX_RUN_FAILED):
                reasons[ask] = FIXER_REASON_LAST_RUN.format(ask=ask, status=own[-1]["status"])
            elif report_status.get(ask) == FIX_NEEDS_LEAD:
                reasons[ask] = FIXER_REASON_REPORT.format(ask=ask, status=FIX_NEEDS_LEAD)
    return reasons


def is_crash(code: int) -> bool:
    """True when the driver died by a signal (a negative Popen code) or exited with a code EXIT_CODES does not name (an uncaught error)."""
    return code < 0 or code not in EXIT_CODES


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
    stopped: Callable[[], bool] = lambda: False,
) -> int:
    """Run the driver; on a block with open asks run one fixer session and relaunch the driver. Returns the last exit code.

    The run history comes from the fixer_run rows stored in the block folder, so a relaunched driver sees the runs of an earlier one.
    A crashed driver (is_crash) is relaunched while the driver_restart rows of its block folder since the newest lead retry are under
    settings.max_restarts; at the limit the block text is written and the last code returned. With the fixer disabled (settings.enabled
    False) a crash is returned at once, as before. STOPPED() True (a signal the parent forwarded to the driver) never restarts it.
    An ask that no_fixer_reasons gives a reason gets no session (one stderr line names the reasons); the other asks run.
    The loop stops and returns the blocked code when the driver exits with another code or the stage has no open asks,
    when every ask has a reason, or when a run ends needs-lead or failed after its extra attempts.
    A run that ends failed gets extra sessions with another approach while the block has extra attempts left
    (settings.max_extra_attempts); a needs-lead run gets none.
    A run that raises or is interrupted is recorded as failed, then the exception goes on.
    settings.notify sends the decision lines of each fixer run (_send_decisions); None writes them to stderr.
    """
    while True:
        code = run_driver()
        if settings.enabled and is_crash(code) and not stopped():
            folder = blocked_dir(stage)
            restarts = _restart_count(folder)
            if restarts >= settings.max_restarts:
                _keep_restart_block(folder, code, restarts)
                return code
            fixer_metrics.record_restart(folder, code=code, t=time.time())
            sys.stderr.write(DRIVER_RESTART_LINE.format(code=code, restarts=restarts + 1, limit=settings.max_restarts) + "\n")
            continue
        if code != EXIT_BLOCKED or not settings.enabled:
            return code
        folder = blocked_dir(stage)
        asks = list(read_asks(folder))
        if not asks:
            return code
        digest = block_digest(folder)
        report_status = {ask: _report_status(report_path(folder, ask)) for ask in asks}
        reasons = no_fixer_reasons(fixer_metrics.read_runs(folder), asks, digest, settings.max_runs, report_status, retry_times(folder))
        runnable = [ask for ask in asks if ask not in reasons]
        _say_skips(asks, runnable, reasons)
        if not runnable:
            return code
        status = _run_fixer_attempts(folder, runnable, digest, run_fixer, record, work_dir, settings)
        if status in (FIX_RUN_FAILED, FIX_NEEDS_LEAD):
            return code


def _say_skips(asks: Sequence[str], runnable: Sequence[str], reasons: dict[str, str]) -> None:
    """Write one stderr line with the reasons of the asks that get no fixer session; nothing when none is skipped."""
    if not reasons:
        return
    joined = FIXER_REASON_SEP.join(reasons[ask] for ask in asks if ask in reasons)
    sys.stderr.write((FIXER_SKIP_SOME_LINE if runnable else FIXER_SKIP_ALL_LINE).format(reason=joined) + "\n")


def _close_covers(ask: str, closed: set) -> bool:
    """True when a DONE report in CLOSED closes ASK: a merge step by its own report; a fix-gate step of wave N by the merge-w<N> report, a late fix-gate step (fix-gate-w<N>-late<k>) by the merge-w<N>-late<k> report (close_wave records the repaired ladder's step); a batch fix-gate step (fix-gate-b<k>) by the merge-b<k> report (close_batch)."""
    if ask.startswith((MERGE_STEP_PREFIX, MERGE_BATCH_STEP_PREFIX)):
        return ask in closed
    m = re.match(rf"{FIX_GATE_KEY_STEP_PREFIX}((?:{WAVE_KEY_PREFIX}|{BATCH_KEY_PREFIX})\d+)(-late\d*)?", ask)
    return m is not None and f"{MERGE_KEY_STEP_PREFIX}{m[1]}{m[2] or ''}" in closed


def _missing_retries(folder: str, asks: Sequence[str], since: float) -> list[str]:
    """The asks of ASKS (the fallback ask excepted) with no retry or skip event of time >= SINCE in the orch log of FOLDER.

    A wave merge ask (id starting with MERGE_STEP_PREFIX) also counts as answered by a DONE report event of time >= SINCE for it,
    and a fix-gate ask (fix-gate-w<N>...) by the DONE report of its wave merge step: a retry written after --close-wave would forget the close record.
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
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(FIXER_RETRY_REFUSED_NOTE.format(reason=reason) + "\n")
        refused.append((ask, reason))
    return refused


def _run_fixer_attempts(folder: str, runnable: list[str], digest: str, run_fixer: RunFixer, record: Record, work_dir: str, settings: FixerSettings) -> str:
    """One fixer session on RUNNABLE, then extra sessions while the last run ends failed and extra attempts are left; -> the status of the last run.

    A run that ends needs-lead gets no extra session: the decision goes to the lead. Each extra session gets FIXER_EXTRA_BRIEF: it names the fix reports of the earlier run and orders another approach.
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
        status = _run_status(reports, work_dir)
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
    _send_decisions(settings.notify, folder, work_dir, runnable, reports)
    return status


def _read_decision(path: str) -> str | None:
    """The decision line of a fix report, or None when the file is missing, unreadable or has no decision line."""
    try:
        with open(path, encoding="utf-8") as fh:
            return report_decision(fh.read())
    except OSError:
        return None


def _send_decisions(notify: Sender | None, folder: str, work_dir: str, asks: list[str], reports: list[str]) -> None:
    """Send one message per decision line of the fix reports of a run, naming project, stage and ask.

    NOTIFY gives the sender; None, a send that gives False and a send that raises (OSError, ValueError) write the text to stderr.
    A send error never changes the run.
    """
    for ask, path in zip(asks, reports, strict=True):
        decision = _read_decision(path)
        if decision is None:
            continue
        text = FIX_DECISION_NOTICE.format(project=os.path.basename(work_dir), stage=os.path.basename(folder), ask=ask, decision=decision)
        try:
            sent = notify is not None and notify(text)
        except (OSError, ValueError):
            sent = False
        if not sent:
            sys.stderr.write(text + "\n")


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
        return session_mod.session(claude.claude_args(FIXER, None, None, prompt, cwd), cwd, None)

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
