"""The wake checks of the backlog.md loop: the probes of the locks a running batch holds, and the one decision a wake takes.

unfinished_batch names the batch before this one when its work is not on the release branch.
The probes take no lock file: a shared flock is tried and dropped at once. wake_decision is pure: it returns the first decision whose case holds, in the Wake order of the later doc."""

import fcntl
import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from . import plan_run_lock
from .backlog_state import BacklogStateError, HistoryRow, LoopState
from .configuration import BACKLOG_LOOP_LOCK_FILE, BACKLOG_PHASE_GIVING_UP, FEATURE_LOCK, STAGE_LOCK
from .configuration.backlog_chain import BACKLOG_UNFINISHED_SKIP
from .driver_probe import other_driver

logger = logging.getLogger(__name__)


class Wake(StrEnum):
    """One decision of a wake. The loop acts on it; no decision runs a model."""

    PAUSED = "paused"
    PLAN_LOCKED = "plan_locked"
    WAVE_LOCKED = "wave_locked"
    RESUME = "resume"
    NO_ENTRY = "no_entry"
    ONLY_BLOCKED = "only_blocked"
    DIRTY = "dirty"
    WRONG_BRANCH = "wrong_branch"
    FOREIGN_BRANCH = "foreign_branch"
    START = "start"


@dataclass(frozen=True, slots=True)
class WakeFacts:
    """What one wake sees: the pause flag, the running-batch locks, the open batch, the backlog entries and the checkout."""

    paused: bool
    plan_locked: bool
    wave_locked: bool
    batch_open: bool
    open_entries: int
    blocked_entries: int
    dirty: bool
    on_release: bool
    foreign_branch: bool = False  # an open batch on neither its work branch nor the release branch


def _shared_held(lock) -> bool:
    """-> True when another holder has the lock file LOCK exclusively. A shared flock is tried and dropped at once; no lock file is created."""
    try:
        fd = os.open(lock, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:  # EWOULDBLOCK: a run holds it exclusively
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def plan_run_held(repo) -> bool:
    """-> True when a cs-plan run holds the plan run lock of REPO. A shared flock is tried and dropped at once; no lock file is created."""
    return _shared_held(plan_run_lock.lock_path(str(repo)))


def loop_lock_held(repo) -> bool:
    """-> True when a loop run holds the loop lock of REPO. A probe: the lock is never taken and no file is created."""
    return _shared_held(LoopState(Path(repo)).folder / BACKLOG_LOOP_LOCK_FILE)


def feature_lock_held(folder) -> bool:
    """-> True when a wave driver holds the feature lock (STAGE_LOCK) in the folder FOLDER. A probe: no lock is taken and no file is created."""
    return _shared_held(Path(folder) / STAGE_LOCK)


def loop_lock_refusal(repo, batch_env: str | None) -> str | None:
    """-> the refusal text when the backlog loop holds its loop lock in REPO and BATCH_ENV (the batch name the driver runs for) is not the open batch's name; None when the run may go on. A free lock, or a batch state with no holder, refuses nothing."""
    state = LoopState(Path(repo))
    lock = state.folder / BACKLOG_LOOP_LOCK_FILE
    if not _shared_held(lock):
        return None
    try:
        batch = state.load_batch()
    except BacklogStateError:  # an unreadable batch state names no batch: the held lock refuses
        batch = None
    if batch is not None and batch_env == batch.batch:
        return None
    return f"blocked: the backlog loop holds {lock}; a hand-started run is refused, only the batch's own driver may run here"


def wave_held(repo) -> bool:
    """-> True when a wave driver of any stage of REPO is live (see other_driver)."""
    return other_driver(str(repo), None) is not None  # no own stage: any live driver is a rival


def launch_refused(repo, folder, batch_env: str | None) -> bool:
    """-> True when a driver started now in REPO for the feature folder FOLDER would be refused: its feature lock is held, a driver of any stage is live, or the
    backlog loop holds REPO for another batch than BATCH_ENV. A probe: no lock is taken."""
    return _shared_held(Path(folder) / FEATURE_LOCK) or wave_held(repo) or loop_lock_refusal(repo, batch_env) is not None


def wake_decision(facts: WakeFacts) -> Wake:
    """-> the first decision whose case holds, in the Wake order: paused, plan run lock, wave lock, open batch (foreign branch first), no entry, only blocked entries, dirty checkout, wrong branch, else start."""
    cases = (
        (facts.paused, Wake.PAUSED),
        (facts.plan_locked, Wake.PLAN_LOCKED),
        (facts.wave_locked, Wake.WAVE_LOCKED),
        (facts.batch_open, Wake.FOREIGN_BRANCH if facts.foreign_branch else Wake.RESUME),
        (facts.open_entries == 0 and facts.blocked_entries == 0, Wake.NO_ENTRY),
        (facts.open_entries == 0, Wake.ONLY_BLOCKED),
        (facts.dirty, Wake.DIRTY),
        (not facts.on_release, Wake.WRONG_BRANCH),
    )
    return next((wake for holds, wake in cases if holds), Wake.START)


class UnmergedGit(Protocol):
    """The part of the checkout that tells whether the work of a batch is on the release branch."""

    def work_branch(self, batch: str) -> str: ...

    def has_unmerged(self, work: str) -> bool: ...

    def update_release(self) -> str: ...


def unfinished_batch(git: UnmergedGit, history: Sequence[HistoryRow]) -> str:
    """-> the skip reason when the last batch gave up and its work branch still holds work the release branch lacks, else "". The release branch is
    updated from its origin before the verdict, so a branch merged on the remote does not hold the loop."""
    if not history or history[-1].result != BACKLOG_PHASE_GIVING_UP:
        return ""
    batch = history[-1].batch
    work = git.work_branch(batch)
    if not git.has_unmerged(work):
        return ""
    if failed := git.update_release():
        logger.warning("release branch not updated before the check of %s: %s", work, failed)
    return BACKLOG_UNFINISHED_SKIP.format(batch=batch, branch=work) if git.has_unmerged(work) else ""
