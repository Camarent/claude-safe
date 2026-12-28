"""One wake of the loop on one project: checks, lock, resume or start a batch, finish it.
Every outside call comes through LoopPorts or WakeSettings; this module imports no real client. Contract: docs/modules/backlog.md (C4 to C7)."""

import logging
import re
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .backlog_batch import batch_name, write_batch, write_feature_batch
from .backlog_checks import Wake, WakeFacts, plan_run_held, wake_decision, wave_held
from .backlog_drive import DriveSettings, drive, recorded_session
from .backlog_file import BacklogError, BacklogStore, Entry, brief_path, parse_line
from .backlog_finish import FinishResult, close_ids, finish_given_up, finish_landed
from .backlog_message import (
    BLOCKED,
    CLOSED,
    LEFT,
    BatchEnd,
    Outcome,
    batch_cost,
    batch_start_message,
    chain_cost,
    end_message,
    fit,
    header,
    plain,
    self_fed,
    short_title,
    skip_message,
)
from .backlog_ports import LoopPorts
from .backlog_prune import PrunedFolder
from .backlog_queue import held_features, next_batch, queue_order
from .backlog_retro import run_retro
from .backlog_send import deliver, flush
from .backlog_state import BatchState, HistoryRow, LoopState
from .configuration import (
    BACKLOG_BATCH_ENTRIES_FILE,
    BACKLOG_BATCH_FEEDBACK_DIR,
    BACKLOG_FEATURE_KIND,
    BACKLOG_LOOP_LOG_FILE,
    BACKLOG_LOOP_STUCK_HOURS,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_PHASE_LANDED,
    BACKLOG_PHASE_PLANNED,
    BACKLOG_PHASE_PREPARED,
    BACKLOG_PHASE_SYNCED,
    BACKLOG_REASON_RESUME_LIMIT,
    PHASES_DIR,
    TASKS_FILE,
    WORK_DIR,
)
from .configuration.backlog_chain import BACKLOG_LOOP_SELF_FILED_LIMIT, BACKLOG_SELF_FILED_SKIP
from .configuration.blocked_notice import (
    BACKLOG_OPEN_DECISION,
    BACKLOG_OPEN_NOTE,
    BACKLOG_OPEN_REASON_LABEL,
    BACKLOG_OPEN_RESULT,
    BLOCKED_NOTICE_DECISION_LABEL,
)
from .stuck_reminder import no_driver

logger = logging.getLogger(__name__)

TASK_LINE = re.compile(r"^- (task-\S+) (.+?)(?: - |$)")  # a TASKS.md task line: its id, then its title up to the metadata

RESUMABLE_PHASES = (BACKLOG_PHASE_PREPARED, BACKLOG_PHASE_PLANNED)  # phases a resume past resume_max gives up on
# a running plan or driver says nothing about the checkout, so the last skip reason stays
SKIP_ENDING_DECISIONS = (Wake.START, Wake.RESUME, Wake.NO_ENTRY, Wake.ONLY_BLOCKED)


class WakeGit(Protocol):
    """The checkout of the project: its branch state and the two steps of finishing a batch."""

    def release_branch(self) -> str: ...

    def branch(self) -> str: ...

    def is_dirty(self) -> bool: ...

    def work_branch(self, batch: str) -> str: ...

    def update_release(self) -> str: ...

    def park(self, work: str) -> str: ...


@dataclass(frozen=True, slots=True)
class WakeSettings:
    """What one wake of a project needs: its checkout, its launcher and its limits, the block files of a batch, the retro numbers command of a batch, the command the skip message names to pause the loop, the most characters of one message, the most queue entries one batch of a wake takes, the gh login refusal text ('' when gh is logged in) that holds a new batch or a resume, and what the stuck reminder reads: the watched folders, the hours a stop may stay blocked, and the driver check of a folder."""

    git: WakeGit
    launcher: str | None
    replans: int
    retries: int
    resume_max: int
    block_files: Callable[[str], Sequence[str]]
    retro_command: Callable[[str], Sequence[str]]
    pause_command: str
    message_limit: int
    batch_cap: int
    gh_refusal: Callable[[], str]
    watched: Sequence[Path] = ()
    stuck_hours: float = BACKLOG_LOOP_STUCK_HOURS
    driver_live: Callable[[Path], bool] = no_driver
    self_filed_limit: int = BACKLOG_LOOP_SELF_FILED_LIMIT  # the self-fed count at which only entries from a person start a batch
    prune: Callable[[Path, bool], Sequence[PrunedFolder]] | None = None  # the batch folder prune of REPO (dry_run flag); None deletes nothing
    store: Callable[[Path], BacklogStore] | None = (
        None  # the queue store of REPO, handed in by the entry script; None refuses the wake, so no queue file is ever picked here
    )


class RunRefusedError(BacklogError):
    """A cs-backlog run refused before anything ran: the message names what holds the checkout or which id is wrong."""


@dataclass(frozen=True, slots=True)
class _Run:
    """The parts one wake of a project works with."""

    repo: Path
    state: LoopState
    store: BacklogStore
    ports: LoopPorts
    settings: WakeSettings


def _queue_store(repo: Path, settings: WakeSettings) -> BacklogStore:
    """-> the queue store of REPO from the store factory in SETTINGS. Raises RunRefusedError when the factory is
    missing: a wake never picks a queue file itself."""
    if settings.store is None:
        raise RunRefusedError("no queue store is given to the wake: refused, nothing ran")
    return settings.store(repo)


def wake(repo: Path, ports: LoopPorts, settings: WakeSettings) -> bool:
    """Run one wake of the loop on the project at REPO. -> True only when this wake ended a batch as synced with no failure reason, so the chain may start the next one. Returns False at once when another loop run holds the loop lock. An exception from a step propagates; the saved batch state stays, and the lock is released. Raises RunRefusedError before the lock when SETTINGS gives no queue store."""
    store = _queue_store(repo, settings)
    state = LoopState(repo)
    if not state.take_lock():
        return False
    try:
        return _wake_locked(_Run(repo, state, store, ports, settings))
    finally:
        state.give_lock()


def run_chosen(repo: Path, ids: Sequence[str], ports: LoopPorts, settings: WakeSettings) -> None:
    """Run the open entries IDS of the project at REPO as one batch, now, under the loop lock that a wake takes. The pause flag does not stop it. Raises RunRefusedError before any batch folder, state or model call when the loop lock is held, a batch is open, a plan run or wave holds the checkout, the checkout is dirty or off the release branch, gh is not logged in, or an id is unknown, blocked or given twice. An exception from a step propagates as in wake; the saved batch state stays, and the lock is released."""
    store = _queue_store(repo, settings)
    state = LoopState(repo)
    if not state.take_lock():
        raise RunRefusedError("the loop lock is held: another batch runs; run again when it has finished")
    try:
        _run_chosen_locked(_Run(repo, state, store, ports, settings), ids)
    finally:
        state.give_lock()


def _run_chosen_locked(run: _Run, ids: Sequence[str]) -> None:
    repo, state, settings = run.repo, run.state, run.settings
    batch = state.load_batch()
    if batch is not None:
        raise RunRefusedError(f"batch {batch.batch} is open: the next loop wake resumes it; run again after it has finished")
    if plan_run_held(repo):
        raise RunRefusedError("a cs-plan run holds the plan run lock of this checkout: run again when it has finished")
    if wave_held(repo):
        raise RunRefusedError("a wave driver runs in this checkout: run again when it has finished")
    if settings.git.is_dirty():
        raise RunRefusedError("the checkout is dirty: commit or stash its changes, then run again")
    branch, release = settings.git.branch(), settings.git.release_branch()
    if branch != release:
        raise RunRefusedError(f"the checkout is on branch {branch}, not the release branch {release}: switch to {release}, then run again")
    refusal = settings.gh_refusal()
    if refusal:
        raise RunRefusedError(refusal)
    _start_chosen(run, _chosen_entries(run.store, ids))


def _start_chosen(run: _Run, chosen: Sequence[Entry]) -> None:
    """Start the hand-picked CHOSEN entries as one batch; the batch cap does not cut them. A feature runs alone: RunRefusedError before any folder when it is given with other ids, is held back, or has no readable brief."""
    features = [entry for entry in chosen if entry.kind == BACKLOG_FEATURE_KIND]
    if not features:
        _start(run, chosen)
        return
    feature = features[0]
    if len(chosen) > 1:
        raise RunRefusedError(f"feature {feature.id} runs alone: run it with no other id, then run the rest")
    entries = run.store.entries(include_blocked=True)
    if any(held.id == feature.id for held in held_features(entries)):
        raise RunRefusedError(
            f"feature {feature.id} is held back by blocked feature {_holding_feature(entries, feature.id)}: release that one first, then run again"
        )
    try:
        brief = brief_path(run.repo, feature)
    except BacklogError as err:
        raise RunRefusedError(str(err)) from err
    _start_feature(run, feature, brief)


def _wake_locked(run: _Run) -> bool:
    state, settings = run.state, run.settings
    if state.is_paused():
        return False
    if settings.prune is not None:
        settings.prune(run.repo, False)  # the wake holds the loop lock: old batch folders go before a batch starts
    flush(run.ports.send, state)
    batch = state.load_batch()
    entries = run.store.entries(include_blocked=True)
    decision, open_count = _wake_decision(run, batch, entries)
    if decision in (Wake.DIRTY, Wake.WRONG_BRANCH, Wake.FOREIGN_BRANCH):
        _skip(run, decision.value, open_count)
        return False
    if decision in (Wake.START, Wake.RESUME) and (refusal := settings.gh_refusal()):
        _skip(run, refusal, open_count)
        return False
    history = state.read_history()
    if decision is Wake.START:
        return _start_wake(run, entries, open_count, history)
    if decision in SKIP_ENDING_DECISIONS:
        state.clear_last_skip()
    if decision is Wake.RESUME and batch is not None:
        return _resume(run, batch)
    return False


def _wake_decision(run: _Run, batch: BatchState | None, entries: Sequence[Entry]) -> tuple[Wake, int]:
    """-> the wake decision for the project at RUN and the count of its open entries. A held feature waits behind a blocked one: it counts as blocked."""
    repo, settings = run.repo, run.settings
    held_ids = {entry.id for entry in held_features(entries)}
    open_count = sum(1 for entry in entries if entry.blocked is None and entry.id not in held_ids)
    branch = settings.git.branch()
    release = settings.git.release_branch()
    facts = WakeFacts(
        paused=False,
        plan_locked=plan_run_held(repo),
        wave_locked=wave_held(repo),
        batch_open=batch is not None,
        open_entries=open_count,
        blocked_entries=len(entries) - open_count,
        dirty=settings.git.is_dirty(),
        on_release=branch == release,
        foreign_branch=batch is not None and branch not in (release, settings.git.work_branch(batch.batch)),
    )
    return wake_decision(facts), open_count


def _start_wake(run: _Run, entries: Sequence[Entry], open_count: int, history: Sequence[HistoryRow]) -> bool:
    """Start the next batch for a START decision. At the self-filed limit a batch of only self-filed entries does not start:
    _skip sends one message. -> the result of _start_queued."""
    picked = _next_picked(run, entries, history)
    if _at_self_filed_limit(run, history) and not picked:
        _skip(run, BACKLOG_SELF_FILED_SKIP.format(limit=run.settings.self_filed_limit), open_count)  # kept out of the clear: the skip text is sent once
        return False
    run.state.clear_last_skip()
    return _start_queued(run, picked)


def _at_self_filed_limit(run: _Run, history: Sequence[HistoryRow]) -> bool:
    """-> True when the last finished batch was self-fed at or above the self_filed_limit setting: only entries from a person may start the next batch."""
    return bool(history) and history[-1].self_fed >= run.settings.self_filed_limit


def _next_picked(run: _Run, entries: Sequence[Entry], history: Sequence[HistoryRow]) -> list[Entry]:
    """-> the next batch the queue picks. At the self-filed limit the pick looks only at the entries the loop did not file itself,
    so a batch of self-filed entries never starts there."""
    if not _at_self_filed_limit(run, history):
        return next_batch(entries, run.settings.batch_cap)
    project = run.repo.name
    outside = [entry for entry in entries if not self_fed(project, (entry.origin,), history)]
    return next_batch(outside, run.settings.batch_cap)


def _skip(run: _Run, reason: str, open_count: int) -> None:
    """Notify a skipped wake once per reason: the same reason as the last skip sends nothing."""
    state, settings = run.state, run.settings
    if state.read_last_skip() == reason:
        return
    state.save_last_skip(reason)
    text = skip_message(run.repo.name, reason, open_count, settings.pause_command, settings.message_limit)
    deliver(text, run.ports.send, state)


def _resume(run: _Run, batch: BatchState) -> bool:
    """Resume an open batch. Past resume_max, a batch before landed gives up with the limit as its note. -> the result of _advance."""
    settings = run.settings
    batch = replace(batch, resumes=batch.resumes + 1)
    if batch.resumes > settings.resume_max and batch.phase in RESUMABLE_PHASES:
        batch = replace(batch, phase=BACKLOG_PHASE_GIVING_UP, note=BACKLOG_REASON_RESUME_LIMIT.format(resume_max=settings.resume_max))
    run.state.save_batch(batch)
    return _advance(run, batch)


def _chosen_entries(store: BacklogStore, ids: Sequence[str]) -> list[Entry]:
    """-> the open entries named by IDS, in the order given. Raises RunRefusedError for an id that is unknown, blocked or given twice."""
    by_id = {entry.id: entry for entry in store.entries(include_blocked=True)}
    chosen: list[Entry] = []
    for entry_id in ids:
        entry = by_id.get(entry_id)
        if entry is None:
            raise RunRefusedError(f"no entry {entry_id} in the backlog: the id is unknown")
        if entry.blocked is not None:
            raise RunRefusedError(f"entry {entry_id} is blocked ({entry.blocked}): release it first, then run again")
        if any(picked.id == entry_id for picked in chosen):
            raise RunRefusedError(f"entry {entry_id} is given twice: name each id once")
        chosen.append(entry)
    return chosen


def _holding_feature(entries: Sequence[Entry], entry_id: str) -> str:
    """-> the id of the first blocked feature before the feature ENTRY_ID in queue order: the one that holds it back. Empty when none does."""
    holder = ""
    for entry in queue_order(entries):
        if entry.id == entry_id:
            return holder
        if not holder and entry.blocked is not None and entry.kind == BACKLOG_FEATURE_KIND:
            holder = entry.id
    return holder


def _start_queued(run: _Run, picked: Sequence[Entry]) -> bool:
    """Start the batch that next_batch picked: one feature alone, or small entries together. A feature whose brief is missing is blocked with the reason, and one message names it; no folder or state is written. -> the result of _advance, False when no batch started."""
    head = picked[0]
    if head.kind != BACKLOG_FEATURE_KIND:
        return _start(run, picked)
    try:
        brief = brief_path(run.repo, head)
    except BacklogError as err:
        run.store.block(head.id, str(err))
        text = skip_message(run.repo.name, str(err), len(run.store.entries()), run.settings.pause_command, run.settings.message_limit)
        deliver(text, run.ports.send, run.state)
        return False
    return _start_feature(run, head, brief)


def _start(run: _Run, entries: Sequence[Entry]) -> bool:
    """Open a batch of ENTRIES (open entries only): its folder with the feedback and prompt, then advance it. -> the result of _advance."""
    return _open(run, entries, lambda folder: write_batch(folder, entries))


def _start_feature(run: _Run, entry: Entry, brief: Path) -> bool:
    """Open a batch of the feature ENTRY alone, with the brief at BRIEF as its prompt, then advance it. -> the result of _advance."""
    return _open(run, (entry,), lambda folder: write_feature_batch(folder, entry, brief))


def _open(run: _Run, entries: Sequence[Entry], write: Callable[[Path], None]) -> bool:
    """Make the batch folder, fill it through WRITE, save the batch state in phase prepared, then advance it. Any failed write, OSError included, removes the folder again and re-raises. -> the result of _advance."""
    now = run.ports.now()
    work_root = run.repo / WORK_DIR
    taken = {path.name for path in work_root.iterdir()} if work_root.is_dir() else set()
    name = batch_name(now, taken)
    folder = work_root / name
    folder.mkdir(parents=True)
    try:
        write(folder)
        (folder / BACKLOG_LOOP_LOG_FILE).touch()  # the live log the plan and driver commands write; the start message names it
    except BaseException:  # cleanup on every failure, then re-raise: a stray folder would look like an open batch to the next wake
        shutil.rmtree(folder)
        raise
    batch = BatchState(
        batch=name,
        ids=tuple(entry.id for entry in entries),
        origins=tuple(entry.origin for entry in entries),
        titles=tuple(short_title(entry.problem) for entry in entries),
        phase=BACKLOG_PHASE_PREPARED,
        replans=0,
        retries=0,
        resumes=0,
        started=now.isoformat(),
        note="",
    )
    run.state.save_batch(batch)
    log_path = str((folder / BACKLOG_LOOP_LOG_FILE).absolute())
    start = batch_start_message(run.repo.name, name, batch.ids, batch.titles, run.settings.pause_command, run.settings.message_limit, log_path)
    deliver(start, run.ports.send, run.state)
    return _advance(run, batch)


def _advance(run: _Run, batch: BatchState) -> bool:
    """Drive the batch to landed or giving_up, finish it, and when it is finished send its end message and record it. A landed batch whose sync failed stays open for the next wake and sends its open notice once. -> True only when the batch ends synced with no failure reason."""
    if batch.phase != BACKLOG_PHASE_SYNCED:
        batch = drive(batch, run.state, run.ports, _drive_settings(run.repo, run.settings))
    finish = _finish(run, batch)
    if finish.phase == BACKLOG_PHASE_LANDED:
        _notify_open(run, batch, finish.reason)
        return False
    _end(run, batch, finish)
    return finish.phase == BACKLOG_PHASE_SYNCED and not finish.reason


def _notify_open(run: _Run, batch: BatchState, reason: str) -> None:
    """Send the open notice of a landed batch whose sync failed: the batch, the plain reason and the decision needed.
    The note marks the send, so a later failed wake of the batch sends nothing.
    The mark is saved before the send, as _skip does."""
    if batch.note == BACKLOG_OPEN_NOTE:
        return
    run.state.save_batch(replace(batch, note=BACKLOG_OPEN_NOTE))
    text = fit(
        [header(run.repo.name, batch.batch, BACKLOG_OPEN_RESULT)],
        [f"{BACKLOG_OPEN_REASON_LABEL}{plain(reason)}", f"{BLOCKED_NOTICE_DECISION_LABEL}{BACKLOG_OPEN_DECISION}"],
        [],
        run.settings.message_limit,
    )
    deliver(text, run.ports.send, run.state)


def _drive_settings(repo: Path, settings: WakeSettings) -> DriveSettings:
    return DriveSettings(
        repo=repo,
        launcher=settings.launcher,
        replans=settings.replans,
        retries=settings.retries,
        block_files=settings.block_files,
    )


def _finish(run: _Run, batch: BatchState) -> FinishResult:
    """-> the batch's result: phase landed with the reason when a landed batch stays open after a failed sync, else the finished result. A synced result names every batch id, also one closed before this call."""
    state, store, settings = run.state, run.store, run.settings
    if batch.phase == BACKLOG_PHASE_GIVING_UP:
        return finish_given_up(batch, state, store, lambda: settings.git.park(settings.git.work_branch(batch.batch)))
    if batch.phase == BACKLOG_PHASE_SYNCED:
        close_ids(store, batch.ids)  # the phase is saved before the close, so a cut run can leave ids open
        return FinishResult(phase=BACKLOG_PHASE_SYNCED, reason="", ids=batch.ids)
    if batch.phase != BACKLOG_PHASE_LANDED:
        raise ValueError(f"batch {batch.batch} ended in phase {batch.phase}: no finish step for it")
    result = finish_landed(batch, state, store, run.ports, run.repo, settings.git.release_branch(), settings.resume_max, settings.git.update_release)
    return result if result.phase == BACKLOG_PHASE_LANDED else replace(result, ids=batch.ids)


def _end(run: _Run, batch: BatchState, finish: FinishResult) -> None:
    """The retro, one end message, one history row, then the state of the batch is dropped."""
    repo, state, store, ports, settings = run.repo, run.state, run.store, run.ports, run.settings
    folder = repo / WORK_DIR / batch.batch
    retro_reason = run_retro(folder, settings.retro_command(batch.batch), _retro_session(repo, ports, batch), ports.command)
    if retro_reason:
        logger.warning("retro of batch %s did not finish: %s", batch.batch, retro_reason)
    project = repo.name
    history = state.read_history()
    cost = batch_cost(folder)
    fed = self_fed(project, batch.origins, history)
    chained = chain_cost(cost, history, fed)
    end = BatchEnd(
        batch=batch.batch,
        project=project,
        seconds=(ports.now() - datetime.fromisoformat(batch.started)).total_seconds(),
        result=finish.phase,
        failure=finish.reason or None,
        outcomes=_outcomes(folder, batch, finish),
        filed=tuple(entry for entry in store.entries(include_blocked=True) if entry.origin == f"{project}@{batch.batch}"),
        self_fed=fed,
        chain_cost=chained,
        run_cost=cost,
        stale=finish.stale,
        unparsed=len(store.unparsed()),
        pause_command=settings.pause_command,
        held=tuple(entry.id for entry in held_features(store.entries(include_blocked=True))),
    )
    deliver(end_message(end, settings.message_limit), ports.send, state)
    state.append_history(HistoryRow(batch=batch.batch, result=finish.phase, ids=finish.ids, self_fed=fed, cost=cost, chain_cost=chained))
    state.drop_batch()


def _retro_session(repo: Path, ports: LoopPorts, batch: BatchState) -> Callable[[str], str | None]:
    """-> the retro's session runner: one recorded headless session in the checkout; None when it ran."""

    def run(prompt: str) -> str | None:
        recorded_session(batch, ports, repo, prompt)
        return None

    return run


def _landed_titles(tasks: str, entry_id: str) -> tuple[str, ...]:
    """The titles of the TASKS.md task lines whose title names the entry id as a whole word, in file order. The metadata after the title does not count."""
    named = re.compile(rf"\b{re.escape(entry_id)}\b")
    return tuple(match.group(2) for line in tasks.splitlines() if (match := TASK_LINE.match(line)) and named.search(match.group(2)))


def _task_lists(folder: Path) -> str:
    """-> the text of the batch's TASKS.md, then of each phase's TASKS.md in phase name order; a phase-less batch has only the first."""
    files = [folder / TASKS_FILE, *sorted((folder / PHASES_DIR).glob(f"*/{TASKS_FILE}"))]
    return "\n".join(path.read_text(encoding="utf-8") for path in files if path.is_file())


def _outcomes(folder: Path, batch: BatchState, finish: FinishResult) -> tuple[Outcome, ...]:
    """One outcome per entry of the batch, read from its feedback file: closed ids of a synced batch, blocked ids of a given-up one, the rest left. A closed entry gets the titles of the task lines that name it, or its done sentence when no line does."""
    feedback = folder / BACKLOG_BATCH_FEEDBACK_DIR / BACKLOG_BATCH_ENTRIES_FILE
    entries = [parsed for line in feedback.read_text(encoding="utf-8").splitlines() if (parsed := parse_line(line)) is not None]
    tasks = _task_lists(folder)
    outcomes = []
    for entry in entries:
        if entry.id in finish.ids and finish.phase == BACKLOG_PHASE_SYNCED:
            outcomes.append(Outcome(entry=entry, status=CLOSED, reason="", landed=_landed_titles(tasks, entry.id) or (entry.done,)))
        elif entry.id in finish.ids:
            outcomes.append(Outcome(entry=entry, status=BLOCKED, reason=batch.note, landed=()))
        else:
            outcomes.append(Outcome(entry=entry, status=LEFT, reason=finish.reason, landed=()))
    return tuple(outcomes)
