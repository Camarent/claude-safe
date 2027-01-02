"""A task that would stop on the project's code goes back to the rung of the dev ladder that was skipped or took no turn, before anyone is asked
(last_resort holds the rules)."""

import os

from . import gate_hide
from .ask_cause import cause_of
from .configuration import DEV, E1_WHY, EXTRA_ROUND_WHY, WORK_DIR
from .configuration.ask_causes import ASK_CODE, RUNG_MARK, RUNG_TEXT, RUNG_WHY
from .configuration.step_texts import EXTRA_ROUND_BRIEF
from .fix_round import since_lead_reset
from .last_resort import dev_rungs, devs_of, no_dev_helps, took_turn
from .run import Run
from .steps_dispatch import dispatch_task, reviews_file
from .steps_history import failed_review_reports
from .util import read_text, write_text


def _stage_dir(a) -> str:
    return os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)


def _rungs(a, task_id: str, evs: list[dict]) -> list:
    """-> last_resort.dev_rungs of the task in the stage log EVS. A run still in flight counts as run: its session row is written after its report."""
    log = since_lead_reset(evs, task_id)
    return dev_rungs(log, devs_of(log, task_id), took_turn(_stage_dir(a), evs) | Run.of(a).in_flight)


def missing_rung(a, task_id: str, evs: list[dict]) -> str | None:
    """-> the lowest model of the dev ladder above those that ran, for a task which stops on the project's code. None when each ran, for a task no dev works
    on, and for a stop no dev can help with. A rung whose session was repeated once, here or by the automatic retry, is not sent again."""
    devs = devs_of(since_lead_reset(evs, task_id), task_id)
    kind, event = cause_of(evs, task_id, _stage_dir(a))
    if kind != ASK_CODE or not devs or not event or no_dev_helps(_stage_dir(a), evs, task_id, event):
        return None

    def repeated(model: str) -> bool:
        mine = [e for e in devs if e.get("model") == model]
        return len(mine) > 1 or any(RUNG_MARK in str(e.get("why")) for e in mine)

    return next((r.name for r in _rungs(a, task_id, evs) if not r.ran and not repeated(r.name)), None)


def stops(a, task_id: str, evs: list[dict], st: dict | None) -> bool:
    """-> True when the next step ST of the task is a stop, and no rung is left to go back to."""
    if st is None or any(e.get("id") in Run.of(a).in_flight for e in devs_of(evs, task_id)):
        return False
    return st["action"] == "ask_main" and missing_rung(a, task_id, evs) is None


def settle(a, task: dict, evs: list[dict], mine: list[dict], st: dict | None, rid: str) -> dict | None:
    """-> the next step ST of TASK, with a stop on the project's code turned into the dev run of its missing rung. That run counts as an extra round: a
    reviewer judges it whatever the tries used."""
    rung = missing_rung(a, task["id"], evs) if st and st["action"] == "ask_main" else None
    if rung is None:
        return st
    event = cause_of(evs, task["id"], _stage_dir(a)).event or {}
    tried = "\n".join(f"- {r.name}: {r.said}" for r in _rungs(a, task["id"], evs) if r.ran)
    reviews = "".join(f"## failed review\n{read_text(e['file'])}\n" for e in failed_review_reports(mine) if e.get("file") != event.get("file"))
    path = reviews_file(a, task, rid)
    text = RUNG_TEXT.format(brief=EXTRA_ROUND_BRIEF, tried=tried, stop=read_text(event.get("file") or ""), reviews=reviews)
    write_text(path, gate_hide.masked(text))
    d = dispatch_task(a, task, rid, DEV, rework=path, free=True, mine=mine)
    return {**d, "model": rung, "why": f"{E1_WHY['a']}; {EXTRA_ROUND_WHY}; {RUNG_WHY.format(model=rung)}"}
