"""A task that would stop on the project's code goes back to the rung of the dev ladder that was skipped or took no turn, before anyone is asked; and a task
of the examiners' extra round never leaves the ladder (last_resort holds the rules)."""

import os

from .ask_cause import cause_of
from .configuration import DEV, E1_WHY, EXTRA_ROUND_WHY, WORK_DIR
from .configuration.ask_causes import ASK_CODE, DEV_LADDER, RUNG_MARK, RUNG_TEXT, RUNG_WHY
from .configuration.exam_fixes import ABOVE_LADDER_ASK, EXAM_LAST_PLAN
from .configuration.step_texts import EXTRA_ROUND_BRIEF
from .fix_round import round_tasks
from .last_resort import dev_rungs, devs_of, since_reset, worked
from .run import Run
from .steps_dispatch import dispatch_task, reviews_file
from .steps_history import failed_review_reports
from .task_text import task_ids
from .util import read_text, write_text


def _stage_dir(a) -> str:
    return os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)


def _took_turns(a, devs: list[dict]) -> set[str]:
    """-> the ids of the dev runs DEVS that took a turn. One still in flight counts: its session row is written after its report. Without any session row each
    counts: nothing tells an empty run."""
    ids, known = {str(e.get("id")) for e in devs}, worked(_stage_dir(a))
    return ids if known is None else ids & (known | Run.of(a).in_flight)


def missing_rung(a, task_id: str, evs: list[dict]) -> str | None:
    """-> the lowest model of the dev ladder that took no turn on a task which stops on the project's code. None when each did, when that rung was sent back
    to already, and for a task no dev works on."""
    log = since_reset(evs, task_id)
    devs = devs_of(log, task_id)
    if cause_of(evs, task_id).kind != ASK_CODE or not devs:
        return None
    rung = next((r.name for r in dev_rungs(log, devs, _took_turns(a, devs)) if not r.ran and r.name in DEV_LADDER), None)
    sent = any(e.get("model") == rung and RUNG_MARK in str(e.get("why")) for e in devs)
    return None if sent else rung


def _leaves_ladder(a, task_id: str, evs: list[dict], st: dict) -> bool:
    """-> True when the step ST runs a dev above the ladder on a task of the examiners' extra round."""
    above = st["action"] == "dispatch" and st.get("role") == DEV and st.get("model") not in (None, *DEV_LADDER)
    return above and task_id in round_tasks(evs, EXAM_LAST_PLAN, task_ids(_stage_dir(a)))


def stops(a, task_id: str, evs: list[dict], st: dict | None) -> bool:
    """-> True when the next step ST of the task is a stop, and no rung is left to go back to."""
    if st is None or any(e.get("id") in Run.of(a).in_flight for e in devs_of(evs, task_id)):
        return False
    return (st["action"] == "ask_main" or _leaves_ladder(a, task_id, evs, st)) and missing_rung(a, task_id, evs) is None


def settle(a, task: dict, evs: list[dict], mine: list[dict], st: dict | None, rid: str) -> dict | None:
    """-> the next step ST of TASK, with a stop on the project's code turned into the dev run of its missing rung. That run counts as an extra round: a
    reviewer judges it whatever the tries used."""
    if st is None or not (st["action"] == "ask_main" or _leaves_ladder(a, task["id"], evs, st)):
        return st
    rung = missing_rung(a, task["id"], evs)
    if rung is None:
        return st if st["action"] == "ask_main" else {"action": "ask_main", "message": ABOVE_LADDER_ASK.format(task=task["id"], model=DEV_LADDER[-1])}
    event = cause_of(evs, task["id"]).event or {}
    log = since_reset(evs, task["id"])
    devs = devs_of(log, task["id"])
    tried = "\n".join(f"- {r.name}: {r.said}" for r in dev_rungs(log, devs, _took_turns(a, devs)) if r.ran)
    reviews = "".join(f"## failed review\n{read_text(e['file'])}\n" for e in failed_review_reports(mine) if e.get("file") != event.get("file"))
    path = reviews_file(a, task, rid)
    write_text(path, RUNG_TEXT.format(brief=EXTRA_ROUND_BRIEF, tried=tried, stop=read_text(event.get("file") or ""), reviews=reviews))
    d = dispatch_task(a, task, rid, DEV, rework=path, free=True, mine=mine)
    return {**d, "model": rung, "why": f"{E1_WHY['a']}; {EXTRA_ROUND_WHY}; {RUNG_WHY.format(model=rung)}"}
