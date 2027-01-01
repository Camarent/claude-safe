"""The dev round after a red Test line or task gate: its rework brief (red_brief), and what follows a red after the Sonnet dev: one dev run on the top model,
then the stop, whose text names the models that ran. This module never imports pipeline.steps."""

import os

from . import red_brief, red_record, stale_base
from .configuration import (
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EVENT_REASON_CODE_KEY,
    FAIL,
    METRICS_LOG,
    SESS_LOST,
    WORK_DIR,
)
from .configuration.event_causes import CODE_NO_TURN, RED_CHECK_NAMES
from .configuration.models import DEV_TOP_MODEL
from .configuration.red_brief import RED_BRIEF_NAME
from .configuration.step_texts import TOP_RUNG_WHY
from .configuration.verdicts import DEV
from .event_cause import script_ids
from .steps_dispatch import dispatch_task, since_lead_reset
from .steps_history import hint
from .util import read_jsonl, read_text, work_path, write_text


def _task_events(a, task, mine) -> list[dict]:
    """-> the events of the task from the whole log: a retry marker hides the red runs a rebase dropped from MINE."""
    return [e for e in (getattr(a, "orch_events", None) or mine) if e.get("task") == task["id"]]


def _reds(events) -> list[tuple[dict, str]]:
    """-> (report event, cause) of every red test run and task gate run in EVENTS, newest first."""
    ids = {cause: script_ids(events, cause) for cause in RED_CHECK_NAMES}
    found = [
        (e, next((c for c in RED_CHECK_NAMES if e.get("id") in ids[c]), "")) for e in reversed(events) if e["ev"] == EV_REPORT and e.get("verdict") == FAIL
    ]
    return [(e, cause) for e, cause in found if cause]


def rework_file(a, task, mine, rid, last) -> str:
    """-> the rework file of dev run RID after the red script report LAST: the newest red of each check since the last dev run, cut to what failed. The report
    itself when it names no red command (a scan finding, a write outside the job)."""
    if not red_brief.parse(read_text(last["file"])):
        return last["file"]
    events = _task_events(a, task, mine)
    since = max((i for i, e in enumerate(events) if e["ev"] == EV_REPORT and e.get("role") == DEV), default=-1)
    dropped = stale_base.rerun_ids(events)
    newest: dict[str, dict] = {}
    for e, cause in _reds(events[since + 1 :]):
        newest.setdefault(cause, e)
    shown = [red_brief.RedReport(RED_CHECK_NAMES[cause], e["file"], e["id"] in dropped, red_record.read(e["file"])) for cause, e in newest.items()]
    files = {report.file for report in shown}
    earlier = [e["file"] for e, _ in _reds(events) if e["file"] not in files]
    path = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), RED_BRIEF_NAME.format(task=task["id"], id=rid), create=True)
    red_record.write(red_record.record_path(path), red_record.joined(report.origin for report in shown))
    write_text(path, red_brief.brief(shown, models_ran(a, task, mine), earlier))
    return path


def models_ran(a, task, mine) -> str:
    """-> the models whose dev sessions of the task took a turn since the lead last reset it, in order, a failed second-provider run marked; "" when the
    metrics hold none."""
    ids = {e["id"] for e in since_lead_reset(a, task, mine) if e["ev"] == EV_DISPATCH and e.get("role") == DEV}
    log = os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage, METRICS_LOG)
    rows = [r for r in read_jsonl(log, quiet=True) if r.get("ev") == "session" and r.get("agent") == DEV and r.get("id") in ids] if os.path.isfile(log) else []
    return ", ".join(f"{r.get('model')} (failed)" if r.get(SESS_LOST) else str(r.get("model")) for r in rows if r.get(SESS_LOST) or r.get("turns"))


def _top_ran(a, task, mine) -> bool:
    """True when a dev run on the top model is in the log since the lead's last reset. Only one that took no turn is none: a run that worked and left no
    report was the one the task gets."""
    events = since_lead_reset(a, task, mine)
    empty = {e.get("id") for e in events if e["ev"] == EV_RETRY and e.get(EVENT_REASON_CODE_KEY) == CODE_NO_TURN}
    return any(e["ev"] == EV_DISPATCH and e.get("role") == DEV and e.get("model") == DEV_TOP_MODEL and e["id"] not in empty for e in events)


def after_sonnet(a, task, mine, rid, last) -> dict:
    """The step after a red check LAST of a Sonnet dev's work: one dev run on the top model, no dev try; red after that too, the stop."""
    if not _top_ran(a, task, mine):
        d = dispatch_task(a, task, rid, DEV, rework=rework_file(a, task, mine, rid, last), free=True, mine=mine)
        return {**d, "model": DEV_TOP_MODEL, "why": TOP_RUNG_WHY}
    events = _task_events(a, task, mine)
    what = next((RED_CHECK_NAMES[c] for c in RED_CHECK_NAMES if last["id"] in script_ids(events, c)), "checks")
    ran = models_ran(a, task, mine)
    return {
        "action": "ask_main",
        "message": f"{task['id']}: {what} still red after the whole dev ladder{f' ({ran})' if ran else ''}; output {last['file']}" + hint(a, task["id"]),
    }
