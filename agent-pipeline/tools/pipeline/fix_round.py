"""A fix-plan round read from the stage log: the tasks it added, and whether its plan is still open."""

from .configuration import (
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    EVENT_KNOWN_KEY,
    KIND_FIX_PLAN,
    MANUAL_RETRY_KEY,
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


def since_lead_reset(evs: list[dict], step: str) -> list[dict]:
    """-> the events of fix-plan round STEP since the lead (or the fixer) last reset it, from the whole log: a run that the start check sent back, or that a
    restarted driver repeats, is no reset, so what is counted here stays bounded."""
    mine = [e for e in evs if e.get("task") == step]
    reset = max((i for i, e in enumerate(mine) if e.get("ev") == EV_RETRY and e.get(MANUAL_RETRY_KEY)), default=-1)
    return mine[reset + 1 :]


def _sent_back(evs: list[dict], step: str) -> list[dict]:
    """-> the retry events by which the start check sent the plan of round STEP back since the last lead reset."""
    return [e for e in since_lead_reset(evs, step) if e.get("ev") == EV_RETRY and e.get(PLAN_CHECK_RETRY)]


def failed_checks(evs: list[dict], step: str) -> int:
    """-> how many plans of round STEP the start check sent back since the last lead reset."""
    return len(_sent_back(evs, step))


def check_note(evs: list[dict], step: str) -> str:
    """-> what the start check said of the last plan of round STEP, while that plan is still to be written again; "" otherwise."""
    return _sent_back(evs, step)[-1]["note"] if step in open_rounds(evs) and failed_checks(evs, step) else ""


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
