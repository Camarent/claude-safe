"""The fix round of a plan review adds to the plan; what a backlog entry asks for stays as it was.

A reviewer once called two right criteria a contradiction with the code that was there, and the fix round rewrote both into the fault the entry complains
about. So a script compares the plan before and after each such round and puts back each Done criterion of an entry's task that lost a clause
(plan_criteria.changes), with its task when that is gone and no other task took over its criteria. Words added to a criterion and new criteria stay.
It cannot tell harmless rewording from a change of meaning, so both are put back and recorded for the examiner. It stops nothing and asks nobody."""

import os
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager

from . import plan_criteria
from . import plan_files as pf
from .configuration.entry_flow import CRITERIA_KEPT_LINE, CRITERIA_MOVED_LINE
from .feature_entries import feature_of_stage_dir, folder_entries
from .util import write_text


def _title(text: str) -> str:
    """-> the title of a task file without its number."""
    return text.lstrip().split("\n", 1)[0].partition(":")[2].strip()


def _now(tid: str, before: Mapping[str, str], after: Mapping[str, str]) -> str:
    """-> the id that task TID of the plan BEFORE has in the plan AFTER the round: an inserted task moves the later numbers. "" when the task is gone."""
    title = _title(before[tid])
    if tid in after and _title(after[tid]) == title:
        return tid
    return next((other for other, text in after.items() if _title(text) == title), tid if tid in after else "")


def _restore_task(d: str, tid: str, text: str, row: dict | None) -> None:
    """Write the file TEXT of task TID, which the round removed, and its ROW of TASKS.md back into folder D."""
    write_text(os.path.join(d, f"{tid}.md"), text)
    rows = pf.read_entries(d)
    if row and all(other["id"] != tid for other in rows):
        pf.write_tasks(d, [*rows, row])


def _put_back(d: str, lost: Iterable[plan_criteria.Change], before: Mapping[str, str], after: Mapping[str, str], rows: Mapping[str, dict]) -> None:
    """Put the criteria LOST between the task files BEFORE and AFTER the round back into folder D. ROWS: the rows of TASKS.md before it."""
    labels: dict[str, list[str]] = {}
    for change in lost:
        tid, label = change.ref.split("/", 1)
        labels.setdefault(tid, []).append(label)
    for tid, names in labels.items():
        if now := _now(tid, before, after):
            done = plan_criteria.with_criteria(after[now], before[tid], names)
            write_text(os.path.join(d, f"{now}.md"), pf.set_task_field(after[now], now, "done", done))
        else:
            _restore_task(d, tid, before[tid], rows.get(tid))


def _task(change: plan_criteria.Change) -> str:
    return change.ref.split("/", 1)[0]


@contextmanager
def gap_round(d: str) -> Iterator[None]:
    """One fix round of a plan review over plan folder D: after it, each criterion it took from a backlog entry is back, unless its task went up in
    other tasks. Each is named in a printed line and recorded for the examiner."""
    entries = folder_entries(feature_of_stage_dir(d))
    before, rows = plan_criteria.snapshot(d), {row["id"]: row for row in pf.read_entries(d)}
    yield
    after = plan_criteria.snapshot(d)
    lost = plan_criteria.changes(before, after, entries)
    plan_criteria.note(d, lost)
    gone = {tid for tid in before if not _now(tid, before, after)}
    moved = {tid for tid in gone if plan_criteria.lives_on(before[tid], after, entries)}  # split or merged: the old task would be a second one
    _put_back(d, (change for change in lost if _task(change) not in moved), before, after, rows)
    for ref, tid in dict.fromkeys((change.ref, _task(change)) for change in lost):
        print((CRITERIA_MOVED_LINE if tid in moved else CRITERIA_KEPT_LINE).format(ref=ref), flush=True)
