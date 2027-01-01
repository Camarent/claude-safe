"""The handoff note of a dev report: what whoever works on the same files next has to know. Its brief asks for it, `cs-report write` checks it, and the
briefs of the tasks that depend on this one carry it."""

import os

from .configuration import ORCH_LOG, WORK_DIR
from .configuration.handoff import (
    HANDOFF_ASKED_KEY,
    HANDOFF_DEPENDS_HEAD,
    HANDOFF_KEY,
    HANDOFF_LEFT_OUT,
    HANDOFF_MISSING,
    HANDOFF_NONE,
    HANDOFF_NOTES_CHARS,
    HANDOFF_REVIEW_HEAD,
)
from .open_findings import dispatch_of
from .plan_files import read_entries
from .report_preflight import earlier_dev_reports
from .steps_history import history
from .util import read_jsonl, read_text
from .verdicts import status_block


def _given(report_text: str) -> str | list[str] | None:
    """-> the note field of a dev report, None when the report has none."""
    return (status_block(report_text) or {}).get(HANDOFF_KEY)


def _lines(given: str | list[str] | None) -> list[str]:
    """-> the lines of the field GIVEN; [] for no field and for the answer HANDOFF_NONE."""
    found = [line.strip() for line in given] if isinstance(given, list) else []
    return [] if [line.lower() for line in found] == [HANDOFF_NONE] else found


def note_of(evs: list[dict], tid: str) -> list[str]:
    """-> the note of task TID from the stage log EVS: that of its newest dev report that has one; an answer `none` replaces no earlier note."""
    reports = reversed(earlier_dev_reports(history(evs, tid), ""))
    return next(filter(None, (_lines(_given(read_text(path))) for path in reports)), [])


def missing(path: str, task: str, report_text: str) -> str:
    """-> why the DONE report REPORT_TEXT of a dev on TASK, about to be written to PATH, lacks its note; "" when it stands. A session whose dispatch event
    does not say that the note was asked (one started by an older version) and a rework with an earlier answer owe none."""
    if _given(report_text) is not None or not dispatch_of(path).get(HANDOFF_ASKED_KEY):
        return ""
    log = os.path.join(os.path.dirname(os.path.dirname(path)), ORCH_LOG)
    earlier = earlier_dev_reports(history(read_jsonl(log, quiet=True), task), path)
    return "" if any(_given(read_text(report)) is not None for report in earlier) else HANDOFF_MISSING


def _block(head: str, notes: dict[str, list[str]]) -> str:
    """-> HEAD with the NOTES by task, "" when there are none. Whole notes only, at most HANDOFF_NOTES_CHARS of them, chosen from the last task back (it saw
    the newest tree); the tasks whose note does not fit are named."""
    rows = {tid: f"{tid}:\n" + "\n".join(f"- {line}" for line in lines) for tid, lines in notes.items() if lines}
    room = HANDOFF_NOTES_CHARS
    kept: set[str] = set()
    for tid, row in reversed(rows.items()):
        if len(row) <= room:
            room -= len(row)
            kept.add(tid)
    left = [tid for tid in rows if tid not in kept]
    texts = [row for tid, row in rows.items() if tid in kept] + ([HANDOFF_LEFT_OUT.format(tasks=", ".join(left))] if left else [])
    return "\n".join(["", head, *texts, ""]) if texts else ""


def depends_note(root: str, stage: str, tid: str, evs: list[dict]) -> str:
    """-> the brief text with the note of each task that TID of STAGE depends on directly; "" when there is none."""
    rows = read_entries(os.path.join(os.path.abspath(root), WORK_DIR, stage))
    depends: list[str] = next((row["depends"] for row in rows if row["id"] == tid), [])
    return _block(HANDOFF_DEPENDS_HEAD, {dep: note_of(evs, dep) for dep in depends})


def review_note(tid: str, evs: list[dict]) -> str:
    """-> the reviewer brief text with the note of task TID itself; "" when its dev left none."""
    return _block(HANDOFF_REVIEW_HEAD, {tid: note_of(evs, tid)})
