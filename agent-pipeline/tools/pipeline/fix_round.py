"""A fix-plan round read from the stage log: the tasks it added, whether its brief asked for the fault class headers, and whether its plan is still open."""

from .configuration import (
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    EVENT_CLASS_ASKED_KEY,
    EVENT_COVER_ASKED_KEY,
    EVENT_KNOWN_KEY,
    KIND_FIX_PLAN,
    PLAN_CHECK_RETRY,
)
from .steps_fields import step_kind


def _dispatches(evs: list[dict]) -> list[dict]:
    """-> the dispatch events of every fix-plan round that recorded the task ids it started from, in log order."""
    return [e for e in evs if e.get("ev") == EV_DISPATCH and step_kind(e) == KIND_FIX_PLAN and e.get(EVENT_KNOWN_KEY) is not None]


def round_tasks(evs: list[dict], step: str, now: list[str]) -> list[str]:
    """-> the ids of NOW (the task ids of the stage) that the fix-plan round STEP added, over all its runs: those it did not start from and that were there
    before another fix-plan round started."""
    rounds = _dispatches(evs)
    added: set[str] = set()
    for i, d in enumerate(rounds):
        if d["task"] == step:
            end = next((e[EVENT_KNOWN_KEY] for e in rounds[i + 1 :] if e["task"] != step), now)
            added |= set(end) - set(d[EVENT_KNOWN_KEY])
    return [tid for tid in now if tid in added]


def _asked(evs: list[dict], step: str, key: str) -> bool:
    """-> True when the newest run of round STEP carries the event field KEY; a round an older version ran does not, so it is not held to a newer rule."""
    mine = [d for d in _dispatches(evs) if d["task"] == step]
    return bool(mine and mine[-1].get(key))


def class_asked(evs: list[dict], step: str) -> bool:
    """-> True when the brief of the newest run of round STEP asked for the fault class headers."""
    return _asked(evs, step, EVENT_CLASS_ASKED_KEY)


def cover_asked(evs: list[dict], step: str) -> bool:
    """-> True when the brief of the newest run of round STEP asked for the audits each task answers."""
    return _asked(evs, step, EVENT_COVER_ASKED_KEY)


def open_rounds(evs: list[dict]) -> list[str]:
    """-> the fix-plan steps whose plan the start checks sent back and that did not finish since: no DONE report and no skip after that retry."""
    found: dict[str, None] = {}
    for e in evs:
        task = str(e.get("task") or "")
        if e.get("ev") == EV_RETRY and e.get(PLAN_CHECK_RETRY):
            found[task] = None
        elif e.get("ev") == EV_SKIP or (e.get("ev") == EV_REPORT and e.get("verdict") == DONE):
            found.pop(task, None)
    return list(found)


def held_tasks(evs: list[dict], now: list[str]) -> set[str]:
    """-> the task ids of NOW that must wait: their fix plan failed the start checks and is written again first."""
    return {tid for step in open_rounds(evs) for tid in round_tasks(evs, step, now)}
