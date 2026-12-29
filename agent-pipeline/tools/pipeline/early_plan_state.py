"""Early plan state record: a JSON file in a stage folder that says how the early plan of the next phase went.

The record holds the commit the plan was made from, a digest of the Plan.md row it planned,
its status and the planner pid. A record that cannot be read reads as failed.
"""

import hashlib
import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass

from .configuration import (
    EARLY_PLAN_FAILED,
    EARLY_PLAN_FILE,
    EARLY_PLAN_PLANNING,
    EARLY_PLAN_RECORD_KEYS,
    EARLY_PLAN_ROW_FIELDS,
    EARLY_PLAN_STATUSES,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EarlyPlanState:
    """One early plan record: the commit planned from, the row digest, the status and the planner pid."""

    planned_from: str
    digest: str
    status: str
    planner_pid: int


def row_digest(row: Mapping[str, object]) -> str:
    """-> the sha256 hex digest of the Plan.md row ROW over EARLY_PLAN_ROW_FIELDS only (a missing field counts as empty)."""
    picked = {field: row.get(field, "") for field in EARLY_PLAN_ROW_FIELDS}
    return hashlib.sha256(json.dumps(picked, sort_keys=True).encode("utf-8")).hexdigest()


def record_path(d: str) -> str:
    """-> the path of the early plan record in stage folder D."""
    return os.path.join(d, EARLY_PLAN_FILE)


def holds_record(d: str) -> bool:
    """True when stage folder D holds an early plan record, readable or not."""
    return os.path.isfile(record_path(d))


def awaits_pid(d: str) -> bool:
    """True when the record of stage folder D still reads planning with no planner pid: its child has not written a final record yet."""
    record = read_record(d)
    return record is not None and record.status == EARLY_PLAN_PLANNING and record.planner_pid == 0


def write_record(d: str, state: EarlyPlanState) -> None:
    """Write STATE as the early plan record of stage folder D, replacing any earlier one."""
    data = dict(zip(EARLY_PLAN_RECORD_KEYS, (state.planned_from, state.digest, state.status, state.planner_pid), strict=True))
    with open(record_path(d), "w", encoding="utf-8") as fh:
        json.dump(data, fh, sort_keys=True)


def _parse(data: object) -> EarlyPlanState:
    """-> the state of the parsed record DATA; raises ValueError when DATA is not a well-formed record."""
    if not isinstance(data, dict):
        raise ValueError("record is not a JSON object")
    planned_from, digest, status, pid = (data.get(key) for key in EARLY_PLAN_RECORD_KEYS)
    if not isinstance(planned_from, str) or not isinstance(digest, str) or not isinstance(pid, int) or not isinstance(status, str):
        raise ValueError("record field has the wrong type")
    if status not in EARLY_PLAN_STATUSES:
        raise ValueError(f"record status {status!r} is not a known status")
    return EarlyPlanState(planned_from=planned_from, digest=digest, status=status, planner_pid=pid)


def read_record(d: str) -> EarlyPlanState | None:
    """-> the early plan record of stage folder D; None when there is none. A record that cannot be read gives status failed."""
    path = record_path(d)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return _parse(json.load(fh))
    except (OSError, ValueError) as err:
        logger.warning("early plan record %s cannot be read, it reads as failed: %s", path, err)
        return EarlyPlanState(planned_from="", digest="", status=EARLY_PLAN_FAILED, planner_pid=0)
