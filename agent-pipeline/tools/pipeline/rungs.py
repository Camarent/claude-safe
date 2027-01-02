"""Which sessions of a stage really ran: the one definition of a rung, for the stop after a red check, the dev ladder and the last resort."""

import os
from typing import NamedTuple

from .configuration import EV_DISPATCH, EV_REPORT, METRICS_LOG, SESS_LOST
from .configuration.verdicts import DEV
from .event_cause import is_unclear
from .fix_round import since_lead_reset
from .util import read_jsonl


class Rung(NamedTuple):
    """One session that really ran: its step, its model, and whether it was a second-provider run that failed (its step then ran again on claude)."""

    step: str
    model: str
    failed: bool

    def __str__(self) -> str:
        return f"{self.model} (failed)" if self.failed else self.model


def rungs_ran(stage_dir: str, task_id: str, events: list[dict]) -> list[Rung]:
    """-> the dev sessions of TASK_ID that ran (sessions_ran) since the lead or the fixer last reset it, oldest first. EVENTS: the whole log of the stage."""
    return sessions_ran(stage_dir, [e for e in since_lead_reset(events, task_id) if e["ev"] == EV_DISPATCH and e.get("role") == DEV], events)


def sessions_ran(stage_dir: str, sent: list[dict], events: list[dict]) -> list[Rung]:
    """-> the sessions of the dispatches SENT that ran, in that order. A session with model turns in the metrics ran, whichever provider it was on. One
    without a count ran when its report in EVENTS holds a verdict of its own; the report of a session that did nothing says that (NO_TURN_MARK), and then
    it is no rung."""
    log = os.path.join(stage_dir, METRICS_LOG)
    rows = [r for r in read_jsonl(log, quiet=True) if r.get("ev") == "session"] if os.path.isfile(log) else []
    judged = {e.get("id") for e in events if e.get("ev") == EV_REPORT and not is_unclear(e)}
    return [rung for e in sent for rung in _ran(e, [r for r in rows if r.get("id") == e.get("id")], e.get("id") in judged)]


def _ran(sent: dict, rows: list[dict], judged: bool) -> list[Rung]:
    """-> the sessions of the one dispatch SENT that ran: of its metrics ROWS those with turns; JUDGED: its report holds a verdict of its own."""
    step = str(sent.get("id"))
    ran = [Rung(step, str(r.get("model")), bool(r.get(SESS_LOST))) for r in rows if r.get("turns")]
    if judged and all(rung.failed for rung in ran):
        uncounted = next((r for r in rows if not r.get(SESS_LOST)), sent)
        ran.append(Rung(step, str(uncounted.get("model")), False))
    return ran
