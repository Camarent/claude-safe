"""The wake checks of the backlog.md loop: the probes of the locks a running batch holds, and the one decision a wake takes.

The probes take no lock file: a shared flock is tried and dropped at once. wake_decision is pure: it returns the first decision whose case holds, in the Wake order of the later doc."""

import fcntl
import os
from dataclasses import dataclass
from enum import StrEnum

from . import plan_run_lock
from .driver_probe import other_driver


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


def plan_run_held(repo) -> bool:
    """-> True when a cs-plan run holds the plan run lock of REPO. A shared flock is tried and dropped at once; no lock file is created."""
    try:
        fd = os.open(plan_run_lock.lock_path(str(repo)), os.O_RDONLY)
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


def wave_held(repo) -> bool:
    """-> True when a wave driver of any stage of REPO is live (see other_driver)."""
    return other_driver(str(repo), None) is not None  # no own stage: any live driver is a rival


def wake_decision(facts: WakeFacts) -> Wake:
    """-> the first decision whose case holds, in the Wake order: paused, plan run lock, wave lock, open batch (foreign branch first), no entry, only blocked entries, dirty checkout, wrong branch, else start."""
    if facts.paused:
        return Wake.PAUSED
    if facts.plan_locked:
        return Wake.PLAN_LOCKED
    if facts.wave_locked:
        return Wake.WAVE_LOCKED
    if facts.batch_open:
        return Wake.FOREIGN_BRANCH if facts.foreign_branch else Wake.RESUME
    if facts.open_entries == 0 and facts.blocked_entries == 0:
        return Wake.NO_ENTRY
    if facts.open_entries == 0:
        return Wake.ONLY_BLOCKED
    if facts.dirty:
        return Wake.DIRTY
    if not facts.on_release:
        return Wake.WRONG_BRANCH
    return Wake.START
