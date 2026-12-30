"""Does a reminder follow a blocked run: which projects the installed loop timer watches, and whether its stuck reminder covers a stop.

The blocked message is held back only when this says yes, so every doubt answers no: no timer, no recent wake, a loop that sends nothing,
or a stop the reminder leaves out."""

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .backlog_state import LoopState
from .backlog_timer import service_projects
from .configuration import project
from .configuration.backlog_loop import (
    BACKLOG_LOOP_DEFAULT,
    BACKLOG_LOOP_KEY,
    BACKLOG_LOOP_SENDER_KEY,
    BACKLOG_LOOP_WATCH_KEY,
    BACKLOG_SENDER_NONE,
    BACKLOG_STUCK_STATE_FILE,
    BACKLOG_WATCH_FRESH_HOURS,
)
from .stuck_reminder import is_merged, is_stop


def watched_folders(loop_cfg: Mapping[str, Any], repo: Path) -> tuple[Path, ...]:
    """-> the project folders the reminder of the loop at REPO reads: its watch setting, else REPO alone."""
    return tuple(Path(folder) for folder in loop_cfg.get(BACKLOG_LOOP_WATCH_KEY, (repo,)))


def _watches(loop_repo: Path, folder: Path, now: datetime) -> bool:
    """-> True when the loop at LOOP_REPO reads FOLDER, sends messages, and its reminder ran within BACKLOG_WATCH_FRESH_HOURS."""
    loop_cfg = project(loop_repo).get(BACKLOG_LOOP_KEY, BACKLOG_LOOP_DEFAULT)
    if loop_cfg.get(BACKLOG_LOOP_SENDER_KEY, BACKLOG_SENDER_NONE) == BACKLOG_SENDER_NONE:
        return False
    if folder.resolve() not in {path.resolve() for path in watched_folders(loop_cfg, loop_repo)}:
        return False
    state = LoopState(loop_repo).folder / BACKLOG_STUCK_STATE_FILE  # each wake of the reminder writes it
    return state.is_file() and now.timestamp() - state.stat().st_mtime < timedelta(hours=BACKLOG_WATCH_FRESH_HOURS).total_seconds()


def reminder_comes(folder: Path, stage: str, units_dir: Path, now: datetime, merged: Callable[[Path, str], bool]) -> bool:
    """-> True when the stuck reminder of a loop in the timer of UNITS_DIR will report the blocked STAGE of FOLDER if nobody fixes it."""
    watched = any(_watches(loop_repo, folder, now) for loop_repo in service_projects(units_dir))
    return watched and is_stop(folder, stage) and not is_merged(merged, folder, stage)
