"""Read-only replay of recorded orch.jsonl logs: the frozen old why and reason reading against the event cause reader.

Usage: python3 -I decision_replay.py FOLDER. Every ORCH_LOG file under FOLDER is read; nothing is written.
Each dispatch, report and ask event is read twice: by the old reading frozen in this file, and by event_cause. A difference
is printed. Each task file of a log's folder is read twice too: its Covers facts by the frozen prose regexes and by the task text readers.
Exit 1 when a difference lies on an event or a task file without the named field the new reader needs; otherwise exit 0.
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import (
    event_cause,
    event_links,
    no_line_cites,
    plan_e2e,
    plan_rules,
    plan_rules_done,
    report_marks,
    steps_fields,
    steps_history,
    task_text,
    triggers,
)
from pipeline.configuration import (
    CAUSE_JOB_CHECK,
    CAUSE_SCOPE,
    CAUSE_TEST_RUN,
    CODE_OTHER,
    DEV,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_ANSWERS_KEY,
    EVENT_CAUSE_KEY,
    EVENT_EXTRA_ROUND_KEY,
    EVENT_KIND_KEY,
    EVENT_KNOWN_KEY,
    EVENT_MARKS_KEY,
    EVENT_REASON_CODE_KEY,
    FAIL,
    ORCH_LOG,
    REVIEWER,
)
from pipeline.task_text import task_ids
from pipeline.util import read_text

from retro import replay_marks
from retro.replay_old import (
    done_values,
    old_ask_task,
    old_batch_covered,
    old_cause,
    old_e2e,
    old_extra_round,
    old_fix_task_ids,
    old_gate_dispatch,
    old_kind_of_task,
    old_logged,
    old_mock,
    old_no_line_cites,
    old_per_file,
    old_ran_for,
    old_reviewer_before,
    old_subprocess,
    old_unclear,
)

CHECK_CAUSE = "cause"
CHECK_EXTRA_ROUND = "extra_round"
CHECK_LOGGED = "logged"
CHECK_UNCLEAR = "unclear"
CHECK_ASK_TASK = "ask_task"
CHECK_KIND = "kind"
CHECK_FIX_TASKS = "fix_tasks"
CHECK_E2E = "e2e"
CHECK_PER_FILE = "per_file"
CHECK_NO_LINE_CITES = "no_line_cites"
CHECK_MOCK = "mock"
CHECK_SUBPROCESS = "subprocess"
CHECK_REVIEWER_BEFORE = "reviewer_before"
CHECK_GATE_DISPATCH = "gate_dispatch"
CHECK_RAN_FOR = "ran_for"
CHECK_BATCH_COVERED = "batch_covered"


@dataclass
class Difference:
    """One place where the old and the new reading disagree."""

    path: str
    line: int
    check: str
    old: object
    new: object
    has_field: bool


@dataclass
class Replay:
    """The result of a replay: how much was read, and every difference."""

    logs: int = 0
    events: int = 0
    unreadable: int = 0
    differences: list[Difference] = field(default_factory=list)


def find_logs(root: str) -> list[str]:
    """Every ORCH_LOG file under root, sorted; root itself is read, nothing is written."""
    found = []
    for folder, _, names in os.walk(root):
        if ORCH_LOG in names:
            found.append(os.path.join(folder, ORCH_LOG))
    return sorted(found)


# The new reading: the event cause readers, the step kind reader with its dispatch kinds, and the fix task reader.
NEW_READING = SimpleNamespace(
    cause=event_cause.cause,
    extra_round=event_cause.extra_round,
    route_logged=event_cause.route_logged,
    reason_code=event_cause.reason_code,
    ask_task=event_cause.ask_task,
    dispatch_kinds=steps_fields.dispatch_kinds,
    step_kind=steps_fields.step_kind,
    fix_task_ids=triggers.fix_task_ids,
    reviewer_before=event_links.reviewer_before,
    gate_dispatch=event_links.gate_dispatch,
    ran_for=event_links.ran_for,
    batch_covered=event_links.batch_covered,
    e2e_task=task_text.e2e_task,
    is_per_file_task=plan_rules.is_per_file_task,
    asks_no_line_cites=no_line_cites.asks_no_line_cites,
    says_mock=plan_e2e.says_mock,
    says_subprocess=plan_rules_done.says_subprocess,
    report_marks=report_marks.marks,
)


def _checks(e: dict, reader, kinds: dict) -> list[tuple[str, object, object, bool]]:
    """(check, old value, new value, has the named field) for one event. The reader is NEW_READING or a stand-in with its functions; KINDS is its dispatch_kinds of the log."""
    ev = e.get("ev")
    checks: list[tuple[str, object, object, bool]] = []
    if e.get("task") and ev in (EV_DISPATCH, EV_REPORT):
        has_kind = EVENT_KIND_KEY in e or e.get("id") in kinds
        checks.append((CHECK_KIND, old_kind_of_task(e["task"]), reader.step_kind(e, kinds), has_kind))
    if ev == EV_DISPATCH:
        why = e.get("why")
        has_cause = EVENT_CAUSE_KEY in e
        has_round = EVENT_EXTRA_ROUND_KEY in e
        checks += [
            (CHECK_CAUSE, old_cause(why), reader.cause(e), has_cause),
            (CHECK_EXTRA_ROUND, old_extra_round(why), reader.extra_round(e), has_round),
            (CHECK_LOGGED, old_logged(why), reader.route_logged(e), has_cause),
        ]
    elif ev == EV_REPORT:
        checks.append((CHECK_UNCLEAR, old_unclear(e.get("reason")), reader.reason_code(e) != CODE_OTHER, EVENT_REASON_CODE_KEY in e))
    elif ev == event_cause.EV_ASK:
        checks.append((CHECK_ASK_TASK, old_ask_task(e.get("message")), reader.ask_task(e), False))
    return checks


def _log_checks(path: str, evs: list, reader) -> list[tuple[str, object, object, bool]]:
    """(check, old value, new value, has the named field) once per log: the fix task ids over the task files of the log's folder."""
    folder = os.path.dirname(path)
    names = task_ids(folder)
    old = sorted(old_fix_task_ids(evs, set(names)))
    new = sorted(reader.fix_task_ids(evs, [{"id": name} for name in names], folder))
    return [(CHECK_FIX_TASKS, old, new, any(EVENT_KNOWN_KEY in e for e in evs))]


def _mark_checks(e: dict, reader) -> list[tuple[str, object, object, bool]]:
    """(mark name, old value, new value, has the marks field) for a report event whose report file exists; [] for any other event.
    The old side is the frozen text reading of the report file; the new side is the reader's report_marks of the event."""
    path = e.get("file") or ""
    if e.get("ev") != EV_REPORT or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:  # undecodable bytes replaced, as report_marks reads them
            old = replay_marks.old_marks(fh.read())
    except OSError:  # an unreadable report file gives no mark checks; the replay reads on
        return []
    new = reader.report_marks(e)
    return [(key, old[key], new[key], EVENT_MARKS_KEY in e) for key in replay_marks.OLD_MARK_KEYS]


def _id_of(e) -> str | None:
    """The id of an event, None when there is no event."""
    return None if e is None else e.get("id")


def _is_failure(e: dict, test_ids: set) -> bool:
    """True for a report an escalation gate may react to: a reviewer FAIL or ESCALATE, a dev ESCALATE or a test-run FAIL."""
    if e.get("ev") != EV_REPORT:
        return False
    role, verdict = e.get("role"), e.get("verdict")
    return (role == REVIEWER and verdict in (FAIL, ESCALATE)) or (role == DEV and verdict == ESCALATE) or (verdict == FAIL and e.get("id") in test_ids)


def _last_done(evs: list, task) -> int:
    """The position in `evs` of the last dev DONE report of `task`; -1 when there is none."""
    for j in range(len(evs) - 1, -1, -1):
        e = evs[j]
        if e.get("ev") == EV_REPORT and e.get("task") == task and e.get("role") == DEV and e.get("verdict") == DONE:
            return j
    return -1


def _history_checks(evs: list, mine: list, reader, has_field: bool) -> list:
    """(check, old, new, has_field) for the reports of one task history: each dev report's reviewer, each failure's gate, each DONE's runs."""
    out: list[tuple[str, object, object, bool]] = []
    test_ids = event_cause.script_ids(mine, CAUSE_TEST_RUN)
    for i, e in enumerate(mine):
        ref = e.get("id")
        if e.get("ev") != EV_REPORT:
            continue
        if e.get("role") == DEV:
            old_id = _id_of(old_reviewer_before(mine, i))
            out.append((CHECK_REVIEWER_BEFORE, (ref, old_id), (ref, _id_of(reader.reviewer_before(evs, mine, e))), has_field))
            if e.get("verdict") == DONE:
                for cause in (CAUSE_JOB_CHECK, CAUSE_SCOPE):
                    old_ran = old_ran_for(mine, i, cause)
                    out.append((CHECK_RAN_FOR, (ref, cause, old_ran), (ref, cause, reader.ran_for(evs, mine, e, cause)), has_field))
        if _is_failure(e, test_ids):
            old = _id_of(old_gate_dispatch(mine, i))
            out.append((CHECK_GATE_DISPATCH, (ref, old), (ref, _id_of(reader.gate_dispatch(evs, mine, e))), has_field))
    return out


def _batch_checks(evs: list, reader, has_field: bool) -> list:
    """(check, old, new, has_field) for each late merge batch dispatch (its `tasks`) and each task it covers."""
    out = []
    for i, d in enumerate(evs):
        tasks = d.get("tasks")
        if d.get("ev") != EV_DISPATCH or not isinstance(tasks, list):
            continue
        for task in tasks:
            done = _last_done(evs, task)
            out.append((CHECK_BATCH_COVERED, (task, old_batch_covered(evs, i, done)), (task, reader.batch_covered(evs, i, done)), has_field))
    return out


def _pair_checks(evs: list, reader) -> list:
    """(check, old, new, has_field) once per log: the pairing of events by report id, per task history and per late merge batch."""
    has_field = any(EVENT_ANSWERS_KEY in e for e in evs)
    tasks = sorted({e["task"] for e in evs if isinstance(e.get("task"), str) and e["task"]})
    out = []
    for task in tasks:
        out += _history_checks(evs, steps_history.history(evs, task), reader, has_field)
    return out + _batch_checks(evs, reader, has_field)


def _task_checks(folder: str, reader) -> list[tuple[str, str, object, object, bool]]:
    """(task file path, check, old value, new value, has the named field) for each task file of FOLDER. The field is the Covers header: a file without a valid one has no field."""
    out: list[tuple[str, str, object, object, bool]] = []
    for name in task_ids(folder):
        path = os.path.join(folder, name + ".md")
        text = read_text(path)
        has_header = task_text.covers(text) is not None
        new_line_cites = any(reader.asks_no_line_cites(text, value) for value in done_values(text))
        out += [
            (path, CHECK_E2E, old_e2e(text), reader.e2e_task(text), has_header),
            (path, CHECK_PER_FILE, old_per_file(text), reader.is_per_file_task(text), has_header),
            (path, CHECK_NO_LINE_CITES, old_no_line_cites(text), new_line_cites, has_header),
            (path, CHECK_MOCK, old_mock(text), reader.says_mock(text), has_header),
            (path, CHECK_SUBPROCESS, old_subprocess(text), reader.says_subprocess(text), has_header),
        ]
    return out


def _read_events(path: str, replay: Replay):
    """Yield (line number, event dict) for every readable line; an unreadable line is counted and skipped."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for number, raw in enumerate(fh, start=1):
            try:
                e = json.loads(raw)
            except json.JSONDecodeError:
                replay.unreadable += 1
                continue
            if not isinstance(e, dict):
                replay.unreadable += 1
                continue
            yield number, e


def replay(root: str, reader=NEW_READING) -> Replay:
    """Compare the old reading with `reader` over every log under root. Nothing is written. A per-log difference has line 0."""
    result = Replay()
    folders_read = set()
    for path in find_logs(root):
        result.logs += 1
        numbered = list(_read_events(path, result))
        evs = [e for _, e in numbered]
        kinds = reader.dispatch_kinds(evs)
        for number, e in numbered:
            result.events += 1
            for check, old, new, has_field in _checks(e, reader, kinds) + _mark_checks(e, reader):
                if old != new:
                    result.differences.append(Difference(path, number, check, old, new, has_field))
        for check, old, new, has_field in _log_checks(path, evs, reader) + _pair_checks(evs, reader):
            if old != new:
                result.differences.append(Difference(path, 0, check, old, new, has_field))
        folder = os.path.dirname(path)
        if folder not in folders_read:  # the task files of a folder are read once, however many logs it holds
            folders_read.add(folder)
            _task_differences(result, folder, reader)
    return result


def _task_differences(result: Replay, folder: str, reader) -> None:
    """Add to RESULT each task file check of FOLDER where the old and the new value differ; the line is 0."""
    for path, check, old, new, has_field in _task_checks(folder, reader):
        if old != new:
            result.differences.append(Difference(path, 0, check, old, new, has_field))


def _report_line(d: Difference) -> str:
    """One printed line for a difference."""
    return f"{d.path}:{d.line}: {d.check}: old {d.old!r} new {d.new!r}"


def main(argv=None, reader=NEW_READING) -> int:
    ap = argparse.ArgumentParser(description="Read-only old against new event cause reading over recorded logs.")
    ap.add_argument("folder", help="folder searched for every ORCH_LOG file")
    args = ap.parse_args(argv)
    result = replay(args.folder, reader)
    for d in result.differences:
        print(_report_line(d))
    print(f"{result.logs} logs, {result.events} events, {len(result.differences)} differences, {result.unreadable} unreadable lines")
    lacking = [d for d in result.differences if not d.has_field]
    return 1 if lacking else 0


if __name__ == "__main__":
    sys.exit(main())
