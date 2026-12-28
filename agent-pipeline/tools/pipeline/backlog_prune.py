"""Prune of old backlog batch folders: the batch folders the loop opened under WORK_DIR of each watched project, untouched for folder_days.

A folder is deleted only when its whole name is BACKLOG_BATCH_PREFIX plus a BACKLOG_BATCH_TIME_FORMAT stamp, it is a real directory, every
entry in it is older than the limit, no run holds its feature lock, and no registered worktree lies in it. A project-wide doubt (its loop
lock, a live wave driver, a plan run, an open or unreadable batch, a failed worktree list) keeps every folder of that project. Every
other doubt keeps the folder. A symlink inside a folder is removed as a link; its target is never touched. dry_run lists the decisions
and deletes nothing."""

import logging
import os
import shutil
import subprocess
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import backlog_checks, gitx
from .backlog_state import BacklogStateError, LoopState
from .cleanup import newest_mtime
from .configuration import (
    BACKLOG_BATCH_NAME_SEP,
    BACKLOG_BATCH_PREFIX,
    BACKLOG_BATCH_TIME_FORMAT,
    BACKLOG_FOLDER_DAYS_DEFAULT,
    BACKLOG_LOOP_FOLDER_DAYS_KEY,
    BACKLOG_PRUNE_DAY_S,
    GIT_WORKTREE_LINE,
    WORK_DIR,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PruneProbes:
    """The outside reads of one prune: the clock, the worktree list and the lock and batch probes of a project.
    default_probes gives the real ones; a test passes fakes."""

    clock: Callable[[], datetime]  # the aware UTC now
    worktrees: Callable[[Path], Collection[Path]]  # the worktree folders git registers for a repo; raises OSError when they cannot be listed
    wave_held: Callable[[Path], bool]  # True while a wave driver is live in the project
    plan_run_held: Callable[[Path], bool]  # True while a cs-plan run holds the project's plan run lock
    loop_lock_held: Callable[[Path], bool]  # True while a loop run holds the project's loop lock
    open_batch: Callable[[Path], bool]  # True while a batch is open; raises BacklogStateError, OSError or ValueError when the batch state cannot be read
    feature_lock_held: Callable[[Path], bool]  # True while a wave driver holds the feature lock of a batch folder


@dataclass(frozen=True, slots=True)
class PrunedFolder:
    """One batch folder the prune decided on: its project, its name, its age in days, and whether it was deleted (False on a dry run)."""

    project: Path
    name: str
    age_days: float
    deleted: bool


def git_worktrees(repo: Path) -> list[Path]:
    """-> the folders of the worktrees git registers for REPO, the main one included. Raises OSError when git cannot list them."""
    out = gitx.try_out(str(repo), "worktree", "list", "--porcelain")
    if out is None:
        raise OSError(f"git worktree list failed in {repo}")
    return [Path(line[len(GIT_WORKTREE_LINE) :]) for line in out.splitlines() if line.startswith(GIT_WORKTREE_LINE)]


def _open_batch(repo: Path) -> bool:
    return LoopState(repo).load_batch() is not None


def default_probes() -> PruneProbes:
    """The real probes: the system clock, git's worktree list, and the locks and the batch state of each project."""
    return PruneProbes(
        clock=lambda: datetime.now(UTC),
        worktrees=git_worktrees,
        wave_held=backlog_checks.wave_held,
        plan_run_held=backlog_checks.plan_run_held,
        loop_lock_held=backlog_checks.loop_lock_held,
        open_batch=_open_batch,
        feature_lock_held=backlog_checks.feature_lock_held,
    )


def folder_days_of(loop_cfg: Mapping[str, object]) -> int:
    """-> the folder_days setting of the backlog_loop object LOOP_CFG; BACKLOG_FOLDER_DAYS_DEFAULT when unset.
    Raises ValueError unless it is a whole number of days, 0 or more."""
    days = loop_cfg.get(BACKLOG_LOOP_FOLDER_DAYS_KEY, BACKLOG_FOLDER_DAYS_DEFAULT)
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        raise ValueError(f"backlog_loop {BACKLOG_LOOP_FOLDER_DAYS_KEY} must be a whole number of days, 0 or more: {days!r}")
    return days


def is_batch_name(name: str) -> bool:
    """True when NAME is a batch folder name: BACKLOG_BATCH_PREFIX, a dash, and a time stamp in BACKLOG_BATCH_TIME_FORMAT, nothing after it."""
    prefix = f"{BACKLOG_BATCH_PREFIX}{BACKLOG_BATCH_NAME_SEP}"
    if not name.startswith(prefix):
        return False
    try:
        stamp = datetime.strptime(name[len(prefix) :], BACKLOG_BATCH_TIME_FORMAT)
    except ValueError:
        return False
    return name == prefix + stamp.strftime(BACKLOG_BATCH_TIME_FORMAT)


def _project_doubt(repo: Path, probes: PruneProbes) -> str | None:
    """-> why every folder of REPO is kept, None when no project-wide doubt holds."""
    if probes.loop_lock_held(repo):
        return "the loop lock is held"
    if probes.wave_held(repo):
        return "a wave driver is live"
    if probes.plan_run_held(repo):
        return "a plan run holds the plan run lock"
    try:
        if probes.open_batch(repo):
            return "a batch is open"
    except (BacklogStateError, OSError, ValueError) as err:
        return f"the batch state is unreadable: {err}"
    return None


def _worktree_folders(repo: Path, probes: PruneProbes) -> list[Path] | None:
    """-> the resolved worktree folders of REPO; None when the list fails (every folder of the project is then kept)."""
    try:
        return [Path(w).resolve() for w in probes.worktrees(repo)]
    except (OSError, subprocess.SubprocessError):
        logger.exception("backlog batch prune: cannot list the worktrees of %s, keeping its folders", repo)
        return None


def _prune_folder(repo: Path, folder: Path, worktrees: Sequence[Path], probes: PruneProbes, now_s: float, limit_s: float, dry_run: bool) -> PrunedFolder | None:
    """-> the decision on one batch folder when it is old and not doubtful (deleted or, on a dry run, to delete); None when it is kept."""
    if os.path.islink(folder) or not os.path.isdir(folder):
        return None  # a symlink is never followed or deleted as a folder; a file is no batch folder
    walk_errors: list[OSError] = []
    newest = newest_mtime(str(folder), on_error=walk_errors.append)
    if walk_errors:
        logger.warning("backlog batch prune: cannot read %s fully, keeping it: %s", folder, walk_errors[0])
        return None
    age_s = now_s - newest
    if age_s < limit_s:
        return None
    if probes.feature_lock_held(folder):
        return None
    target = folder.resolve()
    if any(w == target or target in w.parents for w in worktrees):
        return None
    age_days = age_s / BACKLOG_PRUNE_DAY_S
    if dry_run:
        logger.info("backlog batch prune (dry run): would delete %s, age %.1f days", folder, age_days)
    else:
        shutil.rmtree(folder)
        logger.info("backlog batch prune: deleted %s, age %.1f days", folder, age_days)
    return PrunedFolder(repo, folder.name, age_days, deleted=not dry_run)


def _prune_project(repo: Path, probes: PruneProbes, now_s: float, limit_s: float, dry_run: bool) -> list[PrunedFolder]:
    work = repo / WORK_DIR
    if os.path.islink(work) or not os.path.isdir(work):
        return []
    doubt = _project_doubt(repo, probes)
    if doubt is not None:
        logger.info("backlog batch prune: keeping every folder of %s: %s", repo, doubt)
        return []
    worktrees = _worktree_folders(repo, probes)
    if worktrees is None:
        return []
    try:
        names = sorted(os.listdir(work))
    except OSError:
        logger.exception("backlog batch prune: cannot list %s, keeping its folders", work)
        return []
    out: list[PrunedFolder] = []
    for name in names:
        if not is_batch_name(name):
            continue
        try:
            rec = _prune_folder(repo, work / name, worktrees, probes, now_s, limit_s, dry_run)
        except OSError:  # one folder's failure is logged; the rest of the project goes on
            logger.exception("backlog batch prune: cannot check or delete %s, keeping it", work / name)
            continue
        if rec is not None:
            out.append(rec)
    return out


def prune_batch_folders(projects: Sequence[Path], probes: PruneProbes, folder_days: int, dry_run: bool = True) -> list[PrunedFolder]:
    """Delete the batch folders older than FOLDER_DAYS under WORK_DIR of each of PROJECTS that no run uses (see the module doc).
    -> the decisions taken, deleted or (dry_run) to delete. folder_days 0 switches the prune off: nothing is read or deleted."""
    if folder_days == 0:
        return []
    now_s = probes.clock().timestamp()
    limit_s = folder_days * BACKLOG_PRUNE_DAY_S
    out: list[PrunedFolder] = []
    for project in projects:
        out.extend(_prune_project(Path(project), probes, now_s, limit_s, dry_run))
    return out
