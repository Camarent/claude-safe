"""The dev round after a red Test line or task gate: its rework brief (red_brief), and the stop after a red of the Sonnet dev, whose text names the models that
ran and holds what failed. This module never imports pipeline.steps."""

import os

from . import red_brief, red_record, stale_base
from .configuration import EV_REPORT, FAIL, WORK_DIR
from .configuration.event_causes import RED_CHECK_NAMES
from .configuration.red_brief import RED_BRIEF_NAME, RED_STOP_NAME
from .configuration.verdicts import DEV
from .event_cause import script_ids
from .rungs import rungs_ran
from .steps_history import hint
from .util import read_text, work_path, write_text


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


def _stage_dir(a) -> str:
    return os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage)


def _shown(events) -> tuple[list[red_brief.RedReport], list[str]]:
    """-> (the newest red of each check since the last dev run of the task EVENTS, the files of the reds before those)."""
    since = max((i for i, e in enumerate(events) if e["ev"] == EV_REPORT and e.get("role") == DEV), default=-1)
    dropped = stale_base.rerun_ids(events)
    newest: dict[str, dict] = {}
    for e, cause in _reds(events[since + 1 :]):
        newest.setdefault(cause, e)
    shown = [red_brief.RedReport(RED_CHECK_NAMES[cause], e["file"], e["id"] in dropped, red_record.read(e["file"])) for cause, e in newest.items()]
    files = {report.file for report in shown}
    return shown, [e["file"] for e, _ in _reds(events) if e["file"] not in files]


def rework_file(a, task, mine, rid, last) -> str:
    """-> the rework file of dev run RID after the red script report LAST: the newest red of each check since the last dev run, cut to what failed. The report
    itself when it names no red command (a scan finding, a write outside the job)."""
    if not red_brief.parse(read_text(last["file"])):
        return last["file"]
    events = _task_events(a, task, mine)
    shown, earlier = _shown(events)
    path = work_path(_stage_dir(a), RED_BRIEF_NAME.format(task=task["id"], id=rid), create=True)
    red_record.write(red_record.record_path(path), red_record.joined(report.origin for report in shown))
    write_text(path, red_brief.brief(shown, ", ".join(map(str, rungs_ran(_stage_dir(a), task["id"], events))), earlier))
    return path


def stop(a, task, mine, last) -> dict:
    """The stop after a red check LAST of the Sonnet dev's work. Its text names the models that ran and a file with what failed, where it began and what each
    dev run reported: cli_wave_ask puts the text of that file into the block, for the fixer or the lead."""
    events = _task_events(a, task, mine)
    shown, earlier = _shown(events)
    rungs = rungs_ran(_stage_dir(a), task["id"], events)
    reports = {e["id"]: e.get("file") for e in events if e["ev"] == EV_REPORT and e.get("role") == DEV}
    path = work_path(_stage_dir(a), RED_STOP_NAME.format(task=task["id"]), create=True)
    write_text(path, red_brief.stopped(shown, [f"{rung.step} {rung}: {reports.get(rung.step) or 'no report'}" for rung in rungs], earlier))
    what = next((RED_CHECK_NAMES[c] for c in RED_CHECK_NAMES if last["id"] in script_ids(events, c)), "checks")
    ran = f" ({', '.join(map(str, rungs))})" if rungs else ""
    return {
        "action": "ask_main",
        "message": f"{task['id']}: {what} still red after the whole dev ladder{ran}; what failed: {os.path.abspath(path)}; output {last['file']}"
        + hint(a, task["id"]),
    }
