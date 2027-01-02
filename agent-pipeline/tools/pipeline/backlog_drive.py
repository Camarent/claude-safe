"""Drive one backlog-loop batch from its saved phase to landed or giving_up: a plan run, at most one re-plan with the gaps, the driver run, and at most two retry sessions. Each action saves its phase and counters before it runs, so a run cut short resumes from the saved state. The launcher command is the LAUNCHER_KEY project setting: the composition root reads it and passes it in DriveSettings.launcher; this module never reads LAUNCHER_KEY itself."""

import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from . import backlog_batch, backlog_landed, fixer_metrics
from .backlog_batch import BacklogBatchError
from .backlog_ports import LoopPorts
from .backlog_state import BatchState, LoopState
from .configuration import (
    BACKLOG_BATCH_PROMPT_FILE,
    BACKLOG_LOOP_AGENT,
    BACKLOG_LOOP_LOG_FILE,
    BACKLOG_MANUAL_BLOCK,
    BACKLOG_NO_BLOCKS,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_PHASE_LANDED,
    BACKLOG_PHASE_PLANNED,
    BACKLOG_PHASE_PREPARED,
    BACKLOG_PLAN_CMD_NAME,
    BACKLOG_PLAN_RUN_ARG,
    BACKLOG_PROMPT_OPT,
    BACKLOG_REASON_DRIVER_EXIT,
    BACKLOG_REASON_MANUAL,
    BACKLOG_REASON_NEEDS_LEAD,
    BACKLOG_REASON_NO_GAPS,
    BACKLOG_REASON_NO_LANDING,
    BACKLOG_REASON_PLAN_EXIT,
    BACKLOG_REASON_SAME_BLOCK,
    BACKLOG_RETRY_BRIEF,
    BACKLOG_RETRY_PROOF,
    BACKLOG_RETRY_REPORT,
    BACKLOG_USAGE_COST_KEY,
    BLOCKED_FILE,
    DRIVER_CMD_NAME,
    ENV_BACKLOG_BATCH,
    EXIT_BLOCKED,
    EXIT_LIMIT,
    FEATURE_OPT,
    FIX_CAUSES,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIXER_FALLBACK_ASK,
    REUSE_OPT,
    RUN_MODE,
    USAGE_TOKEN_KEYS,
    WORK_DIR,
)
from .configuration.ask_causes import BACKLOG_REASON_CAUSE, SIZE_LOOP_LINE
from .fixer_hook import block_state, blocked_dir, left_open, read_open_asks
from .fixer_report import HEADER_FIELDS
from .fixer_run_status import report_path, run_status
from .last_resort import Case, lead_cases
from .plan_run_guard import holds_job


class BacklogDriveError(ValueError):
    """The drive got a batch in a phase it does not start from. The message names the batch and the phase."""


@dataclass(frozen=True, slots=True)
class DriveSettings:
    """What the drive needs from the project: its repo, its launcher setting (None: the driver command DRIVER_CMD_NAME), the most re-plans and retry sessions of one batch, and the block file names of a batch."""

    repo: Path
    launcher: str | None
    replans: int
    retries: int
    block_files: Callable[[str], Sequence[str]]


def drive(state: BatchState, loop_state: LoopState, ports: LoopPorts, settings: DriveSettings) -> BatchState:
    """Run the batch's actions from its saved phase until it is landed or given up. -> the final batch state."""
    while state.phase not in (BACKLOG_PHASE_LANDED, BACKLOG_PHASE_GIVING_UP):
        if state.phase == BACKLOG_PHASE_PREPARED:
            state = _plan(state, loop_state, ports, settings)
        elif state.phase == BACKLOG_PHASE_PLANNED:
            state = _driver(state, loop_state, ports, settings)
        else:
            raise BacklogDriveError(f"batch {state.batch} is in phase {state.phase}: the drive starts at {BACKLOG_PHASE_PREPARED} or {BACKLOG_PHASE_PLANNED}")
    return state


def _plan(state: BatchState, loop_state: LoopState, ports: LoopPorts, settings: DriveSettings) -> BatchState:
    """One plan run. Exit 0 moves to planned. The limit exit with a re-plan left adds the gaps and counts the re-plan; any other failure is a block. add_gaps runs before replans is saved: it is idempotent, so a crash between the two repeats it safely on resume."""
    folder = _folder(settings, state)
    reuse = state.replans > 0 or holds_job(str(folder))
    code = ports.command(_plan_argv(state.batch, folder, reuse), settings.repo, _env(state), folder / BACKLOG_LOOP_LOG_FILE)
    if code == 0:
        return _save(loop_state, state, phase=BACKLOG_PHASE_PLANNED, note="")
    if code == EXIT_LIMIT and state.replans < settings.replans:
        try:
            backlog_batch.add_gaps(folder)
        except BacklogBatchError as err:
            return _block(state, loop_state, ports, settings, BACKLOG_REASON_NO_GAPS.format(error=err))
        return _save(loop_state, state, replans=state.replans + 1, note=BACKLOG_REASON_PLAN_EXIT.format(code=code))
    return _block(state, loop_state, ports, settings, BACKLOG_REASON_PLAN_EXIT.format(code=code))


def _driver(state: BatchState, loop_state: LoopState, ports: LoopPorts, settings: DriveSettings) -> BatchState:
    """One driver run. Exit 0 with a landing step moves to landed; exit 0 without one counts as a block. A block that waits for a person, or whose open ask the fixer gives back, or whose ask needs the lead (_no_session), gives up at once: no retry session is for it. So does one that the retry session left as it was (block_state): the
    driver would stop on the same ask again."""
    folder = _folder(settings, state)
    (folder / BLOCKED_FILE).unlink(missing_ok=True)  # a block file from an earlier run must not read as this run's block
    code = ports.command(_driver_argv(settings.launcher, state.batch), settings.repo, _env(state), folder / BACKLOG_LOOP_LOG_FILE)
    if code == 0 and backlog_landed.landed(settings.repo, state.batch):
        return _save(loop_state, state, phase=BACKLOG_PHASE_LANDED, note="")
    if code == EXIT_BLOCKED and (check := _manual_check(folder)) is not None:
        return _save(loop_state, state, phase=BACKLOG_PHASE_GIVING_UP, note=BACKLOG_REASON_MANUAL.format(check=check))
    if code == EXIT_BLOCKED and (back := left_open(blocked_dir(str(folder)))):
        ask, report, status = back[0]
        return _save(loop_state, state, phase=BACKLOG_PHASE_GIVING_UP, note=BACKLOG_REASON_NEEDS_LEAD.format(ask=ask, report=report, status=status))
    blocked = blocked_dir(str(folder))
    if code == EXIT_BLOCKED and (cases := lead_cases(blocked, read_open_asks(blocked))):
        return _no_session(state, loop_state, ports, settings, list(cases.values()))
    reason = BACKLOG_REASON_NO_LANDING if code == 0 else BACKLOG_REASON_DRIVER_EXIT.format(code=code)
    before = block_state(blocked) if code == EXIT_BLOCKED else None
    after = _block(state, loop_state, ports, settings, reason)
    if before is None or after.phase == BACKLOG_PHASE_GIVING_UP or block_state(blocked) != before:
        return after
    return _save(loop_state, after, phase=BACKLOG_PHASE_GIVING_UP, note=BACKLOG_REASON_SAME_BLOCK.format(reason=reason))


def _no_session(state: BatchState, loop_state: LoopState, ports: LoopPorts, settings: DriveSettings, cases: Sequence[Case]) -> BatchState:
    """A block with asks no model session may take (CASES, last_resort). One that needs the lead ends the batch. Where only an escalation is missing, the
    driver runs again, as it sends that one itself: it counts as a retry, and the same block after it ends the batch. A plan
    far over `max_tasks` is finished work: the loop sends the line that says so and runs it, which costs no retry."""
    lines = "; ".join(case.line for case in cases)
    note = BACKLOG_REASON_CAUSE.format(reason=lines)
    if all(case.restart for case in cases) and note != state.note:
        ports.send(SIZE_LOOP_LINE.format(batch=state.batch, line=lines))
        return _save(loop_state, state, note=note)
    if all(case.missing for case in cases) and note != state.note and _retries_left(state, settings):
        return _save(loop_state, state, retries=state.retries + 1, note=note)
    return _save(loop_state, state, phase=BACKLOG_PHASE_GIVING_UP, note=note)


def _retries_left(state: BatchState, settings: DriveSettings) -> bool:
    """-> True when the batch has a retry left. The extra fixer attempts stored in its folder count as retries too (fixer_metrics.extra_attempts)."""
    return state.retries + fixer_metrics.extra_attempts(_folder(settings, state)) < settings.retries


def _block(state: BatchState, loop_state: LoopState, ports: LoopPorts, settings: DriveSettings, reason: str) -> BatchState:
    """A failed step. With no retry session left the batch gives up on this reason; else one retry session runs and the phase stays, so the failed step runs again."""
    if not _retries_left(state, settings):
        return _save(loop_state, state, phase=BACKLOG_PHASE_GIVING_UP, note=reason)
    state = _save(loop_state, state, retries=state.retries + 1, note=reason)
    _retry_session(state, ports, settings)
    return state


def _manual_check(folder: Path) -> str | None:
    """The first line of the batch folder's block file when it waits for a person (it holds BACKLOG_MANUAL_BLOCK), else None. A missing block file is not a manual block."""
    try:
        text = (folder / BLOCKED_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    if BACKLOG_MANUAL_BLOCK not in text:
        return None
    return text.splitlines()[0]


def _retry_session(state: BatchState, ports: LoopPorts, settings: DriveSettings) -> None:
    """One model session on the blocked batch."""
    blocks = ", ".join(settings.block_files(state.batch)) or BACKLOG_NO_BLOCKS
    prompt = BACKLOG_RETRY_BRIEF.format(batch=state.batch, blocks=blocks, attempts=state.retries)
    blocked = blocked_dir(str(_folder(settings, state)))
    open_asks = read_open_asks(blocked)
    asks = open_asks or [FIXER_FALLBACK_ASK]
    reports = [report_path(blocked, ask) for ask in asks]
    fields = ", ".join(f"`{name}:`" for name in HEADER_FIELDS)
    proof = BACKLOG_RETRY_PROOF if open_asks else BACKLOG_RETRY_REPORT
    prompt += proof.format(status=FIX_FIXED, reports=", ".join(reports), fields=fields, causes=", ".join(FIX_CAUSES), lead=FIX_NEEDS_LEAD)
    record = partial(fixer_metrics.record_run, ask_ids=asks)
    batch_session(state, ports, settings.repo, prompt, record, lambda: run_status(reports, str(settings.repo)))


def batch_session(state: BatchState, ports: LoopPorts, repo: Path, prompt: str, record: Callable[..., None], status_of: Callable[[], str]) -> None:
    """One model session of the loop for the batch, with the batch in its environment, booked through RECORD (fixer_metrics.record_run or record_retro)
    in the batch folder with the status STATUS_OF() gives after it. A session that raises is booked as failed, then the error goes on."""
    folder = repo / WORK_DIR / state.batch

    def book(status: str, usage: dict | None, start: float, end: float) -> None:
        tokens = None if usage is None else sum(usage.get(key, 0) for key in USAGE_TOKEN_KEYS)
        cost = None if usage is None else usage.get(BACKLOG_USAGE_COST_KEY)
        record(folder, start=start, end=end, status=status, spent=(tokens, cost), **fixer_metrics.ran_on(BACKLOG_LOOP_AGENT, usage))

    fixer_metrics.recorded_session(
        lambda: ports.session(prompt, repo, _env(state)),
        book,
        lambda _usage, _start: status_of(),
        clock=lambda: ports.now().timestamp(),
    )


def _save(loop_state: LoopState, state: BatchState, **changes) -> BatchState:
    """Save the batch state with CHANGES before the action that follows it. -> the saved state."""
    new = replace(state, **changes)
    loop_state.save_batch(new)
    return new


def _folder(settings: DriveSettings, state: BatchState) -> Path:
    return settings.repo / WORK_DIR / state.batch


def _env(state: BatchState) -> dict[str, str]:
    return {ENV_BACKLOG_BATCH: state.batch}


def _plan_argv(batch: str, folder: Path, reuse: bool) -> list[str]:
    argv = [BACKLOG_PLAN_CMD_NAME, BACKLOG_PLAN_RUN_ARG, FEATURE_OPT, batch, BACKLOG_PROMPT_OPT, str(folder / BACKLOG_BATCH_PROMPT_FILE)]
    return [*argv, REUSE_OPT] if reuse else argv


def _driver_argv(launcher: str | None, batch: str) -> list[str]:
    head = shlex.split(launcher) if launcher else [DRIVER_CMD_NAME]
    return [*head, RUN_MODE, batch]
