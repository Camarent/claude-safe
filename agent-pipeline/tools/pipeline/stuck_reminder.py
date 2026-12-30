"""The stuck reminder of the backlog loop: one message for a watched project whose run stayed blocked at the same point for the limit.

Each timer wake reads the watched project folders and nothing else: a stage folder with a BLOCKED.md, or the open batch of the loop, that has no live driver. A
stop is a stage and its last step; its clock restarts when the step moves or the stage log grows (progress). The clock and the sent flag live in the loop's own
state file. The clock, the sender and the driver check come through StuckPorts, and so does the merge check: a stage merged by hand with a leftover BLOCKED.md
sends nothing."""

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import fixer_hook
from . import plan_files as pf
from .backlog_landed import landed
from .backlog_merged import never_merged
from .backlog_message import BLOCKED, header, message, plain
from .backlog_send import deliver
from .backlog_state import LoopState
from .blocked_notice import notice_digest, owner_question, stored_blocked_digest
from .configuration import BLOCKED_FILE, BLOCKED_PHASE_HEADER, ORCH_LOG, PHASES_DIR, WORK_DIR
from .configuration.backlog_loop import (
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_STUCK_NAME,
    BACKLOG_STUCK_NO_STEP,
    BACKLOG_STUCK_REASON,
    BACKLOG_STUCK_REASON_LABEL,
    BACKLOG_STUCK_STAGE_LABEL,
    BACKLOG_STUCK_STATE_FILE,
    BACKLOG_STUCK_STEP_KEYS,
    RUN_NOTICE_FILE,
)
from .configuration.blocked_notice import BLOCKED_NOTICE_DECISION_LABEL, BLOCKED_NOTICE_TOOLING
from .entry import PHASES_SEP
from .run import Run
from .util import write_text

logger = logging.getLogger(__name__)

STATE_KEY_SEPARATOR = "::"  # joins a watched folder and a stage into the key of one stop in the state file
PHASE_DONE_STATUS = "done"  # the status cell of a Plan.md phase row that has finished


@dataclass(frozen=True, slots=True)
class StuckPorts:
    """The outside calls of one reminder: the clock, the sender, the driver check of a watched folder (True while a driver runs there) and the merge check of a
    stage."""

    now: Callable[[], datetime]
    send: Callable[[str], bool]
    driver_live: Callable[[Path], bool]
    merged: Callable[[Path, str], bool] = never_merged  # True when the branch or the pull request of a stage of the folder is merged


def no_driver(folder: Path) -> bool:
    """The harmless driver check: no driver runs anywhere, so a stop is never held back by one."""
    return False


@dataclass(frozen=True, slots=True)
class _Stop:
    """Where a watched stage is blocked: its stage folder name, the step of its last log event, and the number of log lines."""

    stage: str
    step: str
    lines: int


def remind(loop: LoopState, folders: Sequence[Path], ports: StuckPorts, hours: float) -> None:
    """Send one message for each stop of each of FOLDERS that stayed at the same point for HOURS, and keep the clock in LOOP's state file. A folder that raises is logged and the next folder still runs."""
    now = ports.now()
    old = _read_state(loop)
    new: dict[str, dict] = {}
    for folder in folders:
        try:
            new.update(_remind_folder(folder, loop, old, ports, now, hours))
        except Exception:  # one watched folder's failure must not stop the others or the wake; the traceback is logged here
            logger.exception("stuck reminder of %s failed", folder)
            new.update(_carry(folder, old))
    _write_state(loop, new)


def _carry(folder: Path, old: dict[str, dict]) -> dict[str, dict]:
    """-> the clock records of FOLDER unchanged, so a wake that does not judge the folder keeps its sent flags."""
    return {key: record for key, record in old.items() if key.startswith(_folder_prefix(folder))}


def _remind_folder(folder: Path, loop: LoopState, old: dict[str, dict], ports: StuckPorts, now: datetime, hours: float) -> dict[str, dict]:
    """-> the clock records of the stops of FOLDER that are still open; a stop past HOURS gets its one message here. A live driver holds the clock: the records wait unchanged."""
    if ports.driver_live(folder):
        return _carry(folder, old)
    kept: dict[str, dict] = {}
    for stop in _stops(folder):
        key = _key(folder, stop.stage)
        record = old.get(key)
        if record is None or record["point"] != [stop.stage, stop.step] or record["lines"] != stop.lines:  # moved or progressed: the clock restarts
            record = {"point": [stop.stage, stop.step], "lines": stop.lines, "since": now.isoformat(), "sent": False}
        if not record["sent"] and now - datetime.fromisoformat(record["since"]) >= timedelta(hours=hours):
            if not _blocked_notified(folder, stop.stage) and not is_merged(
                ports.merged, folder, stop.stage
            ):  # asked once per stop, only when a reminder is due
                deliver(_message(folder, stop, hours), ports.send, loop)
            record = {**record, "sent": True}
        kept[key] = record
    return kept


def is_merged(merged: Callable[[Path, str], bool], folder: Path, stage: str) -> bool:
    """-> the merge check MERGED of STAGE; a check that raises is logged and counts as not merged, so the reminder still goes out."""
    try:
        return merged(folder, stage)
    except Exception:
        logger.exception("merge check of %s in %s failed", stage, folder)
        return False


def is_stop(folder: Path, stage: str) -> bool:
    """-> True when the reminder counts STAGE of FOLDER as blocked now, so its clock runs."""
    return any(stop.stage == stage for stop in _stops(folder))


def _stops(folder: Path) -> list[_Stop]:
    """-> the stops of FOLDER: each stage folder with a BLOCKED.md, and the open batch of the loop of FOLDER. A batch the history records as given up is no stop, and neither is a feature's BLOCKED.md copy of a phase block (the phase sends it). Reads only."""
    root = folder / WORK_DIR
    loop = LoopState(folder)
    given_up = {row.batch for row in loop.read_history() if row.result == BACKLOG_PHASE_GIVING_UP}
    stage_dirs = _stop_dirs(root)
    batch = loop.load_batch()
    if batch is not None:
        stage_dirs.add(root / batch.batch)
    stops = []
    for stage_dir in sorted(stage_dirs):
        stage = stage_dir.relative_to(root).as_posix()
        if stage in given_up or _is_phase_copy(stage_dir, stage_dirs) or _is_finished(folder, stage):
            continue
        lines = _log_lines(stage_dir / ORCH_LOG)
        stops.append(_Stop(stage, _last_step(lines), len(lines)))
    return stops


def _stop_dirs(root: Path) -> set[Path]:
    """-> the folders under ROOT with a BLOCKED.md in a stage layout: `<stage>` or `<feature>/phases/<NN>`. Only those two depths are read; scratch folders of other layouts and deeper paths are never scanned, so they never send."""
    if not root.is_dir():
        return set()
    layouts = (f"*/{BLOCKED_FILE}", f"*/{PHASES_DIR}/*/{BLOCKED_FILE}")
    return {path.parent for pattern in layouts for path in root.glob(pattern) if path.is_file()}


def _is_phase_copy(stage_dir: Path, stage_dirs: set[Path]) -> bool:
    """-> True when STAGE_DIR is a feature whose BLOCKED.md starts with the header of a phase that has its own stop among STAGE_DIRS."""
    blocked = stage_dir / BLOCKED_FILE
    if not blocked.is_file():
        return False
    first = blocked.read_text(encoding="utf-8").split("\n", 1)[0]
    phases = stage_dir / PHASES_DIR
    return any(d.parent == phases and first == BLOCKED_PHASE_HEADER.format(phase=d.name) for d in stage_dirs)


def _is_finished(folder: Path, stage: str) -> bool:
    """-> True when STAGE of FOLDER has finished: its feature landed, every phase of the feature is done,
    or STAGE is a phase whose own row is done. A leftover BLOCKED.md does not count."""
    feature, _, phase = stage.partition(PHASES_SEP)  # no separator: the whole stage is the feature and phase is ""
    if landed(folder, feature):
        return True
    phases = pf.read_phases(Run(dir=str(folder), feature=feature))
    if phases and all(row["status"] == PHASE_DONE_STATUS for row in phases):
        return True
    return bool(phase) and any(row["dir"] == phase and row["status"] == PHASE_DONE_STATUS for row in phases)


def _log_lines(path: Path) -> list[str]:
    """-> the non-empty lines of the stage log at PATH; [] when it is missing."""
    if not path.is_file():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _last_step(lines: Sequence[str]) -> str:
    """-> the step named by the last event of a stage log, or BACKLOG_STUCK_NO_STEP when it names none or is not an object."""
    if not lines:
        return BACKLOG_STUCK_NO_STEP
    try:
        event = json.loads(lines[-1])
    except ValueError:
        return BACKLOG_STUCK_NO_STEP
    if not isinstance(event, dict):
        return BACKLOG_STUCK_NO_STEP
    for key in BACKLOG_STUCK_STEP_KEYS:
        if event.get(key):
            return str(event[key])
    return BACKLOG_STUCK_NO_STEP


def _message(folder: Path, stop: _Stop, hours: float) -> str:
    """-> the reminder text in the loop's message layout: the title line, the reason, the stage, and the owner's question or that none is open."""
    question = owner_question(str(folder / WORK_DIR / stop.stage))
    where = plain(" ".join(part for part in (stop.stage, stop.step) if part))
    return message(
        [
            header(folder.name, BACKLOG_STUCK_NAME, BLOCKED),
            f"{BACKLOG_STUCK_REASON_LABEL}{BACKLOG_STUCK_REASON.format(hours=f'{hours:g}', where=where)}",
            f"{BACKLOG_STUCK_STAGE_LABEL}{plain(stop.stage)}",
            f"{BLOCKED_NOTICE_DECISION_LABEL}{question}" if question else BLOCKED_NOTICE_TOOLING,
        ]
    )


def _blocked_notified(folder: Path, stage: str) -> bool:
    """-> True when the run-notice state file of STAGE's feature keeps the digest of the stop's BLOCKED.md now (the blocked message already went out).

    The digest is taken the same way blocked_notice takes it: of the BLOCKED.md of blocked_dir of the feature folder,
    which is the phase folder the feature block file names.
    """
    feature, _, _ = stage.partition(PHASES_SEP)  # no separator: the whole stage is the feature
    feature_dir = str(folder / WORK_DIR / feature)
    state_path = folder / WORK_DIR / feature / RUN_NOTICE_FILE
    return stored_blocked_digest(str(state_path)) == notice_digest(fixer_hook.blocked_dir(feature_dir))


def _key(folder: Path, stage: str) -> str:
    return f"{_folder_prefix(folder)}{stage}"


def _folder_prefix(folder: Path) -> str:
    return f"{folder}{STATE_KEY_SEPARATOR}"


def _read_state(loop: LoopState) -> dict[str, dict]:
    """-> the clock records of the loop's state file; {} when it does not exist yet or is not valid JSON (the bad file is logged and replaced by the next write)."""
    path = loop.folder / BACKLOG_STUCK_STATE_FILE
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:  # a crash mid-write leaves a truncated file; one bad file must not stop every later wake
        logger.exception("stuck reminder state %s is not valid JSON; starting the clocks again", path)
        return {}


def _write_state(loop: LoopState, state: dict[str, dict]) -> None:
    write_text(loop.folder / BACKLOG_STUCK_STATE_FILE, json.dumps(state, sort_keys=True))
