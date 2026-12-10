"""Per-task step state read from the orch.jsonl events: the current step, the reviewer round and the one-line status of a task, plus the summary over all tasks. Reads only the events (ev dispatch, report, retry, skip; fields task, role, verdict); this module owns the round rule (verdicts_since_reset, task_state_of) that cli_wave delegates to. Line formats and words are the STATUS_LINE_* settings of configuration/tuning.py."""

from collections.abc import Iterable
from typing import NamedTuple

from .configuration import (
    DEV,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    FAIL,
    PASS,
    REVIEWER,
    ROUND_WORD,
    STATUS_LINE_DONE,
    STATUS_LINE_FORMAT,
    STATUS_LINE_OPEN,
    STATUS_LINE_PLAIN,
    STATUS_LINE_RUNNING,
    STATUS_NEXT_RETRY,
    STEP_LABEL_REVIEW,
    STEP_OK,
    TASK_STATE_DONE,
    TASK_STATE_FAILED,
    TASK_STATE_OPEN,
)
from .steps_history import without_reviewer


class TaskStep(NamedTuple):
    """One task's state: done / failed / open, the step it is at (empty when done), whether that step is running, and its status line."""

    task: str
    state: str
    step: str
    running: bool
    line: str


def _after_reset(mine: list[dict]) -> list[dict]:
    """-> the events after the task's last retry or skip; a `retry --from review` keeps the dev's events (a BLOCKED one reads as DONE), as the driver does."""
    i = max([k for k, e in enumerate(mine) if e["ev"] in (EV_RETRY, EV_SKIP)], default=-1)
    if i >= 0 and mine[i]["ev"] == EV_RETRY and mine[i].get("from") == "review":
        return without_reviewer(mine, i) + mine[i + 1 :]
    return mine[i + 1 :]


def _last_at(events: list[dict], ev: str) -> int:
    """-> index of the last event of the given kind, -1 when there is none."""
    return max([k for k, e in enumerate(events) if e["ev"] == ev], default=-1)


def verdicts_since_reset(mine: list[dict]) -> tuple[list[str], str]:
    """-> (reviewer verdicts, last verdict of a non-dev, non-reviewer step) after the task's last retry or skip."""
    after = _after_reset(mine)
    rv = [e["verdict"] for e in after if e["ev"] == EV_REPORT and e.get("role") == REVIEWER]
    steps = [e for e in after if e["ev"] == EV_REPORT and e.get("role") not in (DEV, REVIEWER)]
    return rv, steps[-1]["verdict"] if steps else ""


def _label(role: str) -> str:
    """-> the step name a status line shows for an agent role."""
    return STEP_LABEL_REVIEW if role == REVIEWER else role


def task_state_of(rv: list[str], last: str) -> str:
    """-> done / failed / open of a task from its reviewer verdicts and last step verdict."""
    if PASS in rv or last in STEP_OK:
        return TASK_STATE_DONE
    if last == FAIL or rv.count(FAIL) >= 2:
        return TASK_STATE_FAILED
    return TASK_STATE_OPEN


def task_step(events: list[dict], task: str) -> TaskStep:
    """-> the TaskStep of one task: its state, current step and status line, from the events of the whole orch.jsonl."""
    mine = [e for e in events if e.get("task") == task]
    rv, last = verdicts_since_reset(mine)
    if any(e["ev"] == EV_SKIP for e in mine) or task_state_of(rv, last) == TASK_STATE_DONE:
        return TaskStep(task, TASK_STATE_DONE, "", False, STATUS_LINE_DONE.format(task=task))
    return _open_step(task, _after_reset(mine), rv, last)


def _open_step(task: str, after: list[dict], rv: list[str], last: str) -> TaskStep:
    """-> the TaskStep of a task that is not done: running, not started, or at its last report."""
    report_at = _last_at(after, EV_REPORT)
    dispatch_at = _last_at(after, EV_DISPATCH)
    if dispatch_at > report_at:
        step = _label(after[dispatch_at].get("role", ""))
        return TaskStep(task, TASK_STATE_OPEN, step, True, STATUS_LINE_RUNNING.format(task=task, step=step))
    if report_at < 0:
        return TaskStep(task, TASK_STATE_OPEN, "", False, STATUS_LINE_OPEN.format(task=task))
    return _report_step(task, after[report_at], rv, last)


def _report_step(task: str, report: dict, rv: list[str], last: str) -> TaskStep:
    """-> the TaskStep from the last report: a failed review names its round, anything else is plain."""
    step, verdict = _label(report.get("role", "")), report["verdict"]
    if report.get("role") == REVIEWER and verdict == FAIL:
        line = STATUS_LINE_FORMAT.format(task=task, step=step, verdict=verdict, round_word=ROUND_WORD, round=len(rv), next=STATUS_NEXT_RETRY)
        return TaskStep(task, TASK_STATE_FAILED, step, False, line)
    return TaskStep(task, task_state_of(rv, last), step, False, STATUS_LINE_PLAIN.format(task=task, step=step, verdict=verdict))


def task_line(events: list[dict], task: str) -> str:
    """-> the one-line status of one task (see task_step)."""
    return task_step(events, task).line


def as_done(step: TaskStep) -> TaskStep:
    """-> the step closed as done: a merge step that the retry merge replaced has no state of its own."""
    return TaskStep(step.task, TASK_STATE_DONE, "", False, STATUS_LINE_DONE.format(task=step.task))


def summary(states: Iterable[TaskStep]) -> dict:
    """-> {passed, total, running}: how many tasks are done, how many tasks there are, and the step names of the running ones."""
    rows = list(states)
    return {
        "passed": sum(1 for s in rows if s.state == TASK_STATE_DONE),
        "total": len(rows),
        "running": [s.step for s in rows if s.running],
    }
