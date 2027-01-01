"""Readiness selection of the stage graph: which tasks may start now, and whether a batch's members may merge.

Pure functions: the caller passes the task list, the started and merged ids and the path modes; nothing is read from git or disk.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from .plan_edges import task_conflict

PathModes = list[tuple[str, str]]


@dataclass(frozen=True, slots=True)
class GraphTask:
    """One task of the stage graph: its id and the ids it depends on."""

    id: str
    depends: tuple[str, ...]


def startable(
    tasks: Sequence[GraphTask],
    started: Collection[str],
    merged: Collection[str],
    modes: Mapping[str, PathModes],
    limit: int,
    test_cmd: str | dict[str, str] | None = None,
) -> list[str]:
    """Ids of the tasks that may start now, in task-list order.

    A task qualifies when it is neither started nor merged, every id it depends on is merged, and its path modes
    conflict (plan_edges.task_conflict, TEST_CMD is the project's test command setting) with no started-and-not-merged task and no task chosen earlier in
    this call. At most `limit` ids
    are returned; 0 means no cap.
    """
    busy = [task_id for task_id in started if task_id not in merged]
    chosen: list[str] = []
    for task in tasks:
        if task.id in started or task.id in merged:
            continue
        if not all(dep in merged for dep in task.depends):
            continue
        own = modes.get(task.id, [])
        if any(task_conflict(own, modes.get(other, []), test_cmd) for other in busy + chosen):
            continue
        chosen.append(task.id)
        if limit and len(chosen) >= limit:
            break
    return chosen


def mergeable(members: Sequence[GraphTask], passed: Collection[str], merged: Collection[str]) -> bool:
    """True when every member has passed and every dependency of a member is merged or is itself a member."""
    member_ids = {task.id for task in members}
    if not all(task.id in passed for task in members):
        return False
    return all(dep in merged or dep in member_ids for task in members for dep in task.depends)
