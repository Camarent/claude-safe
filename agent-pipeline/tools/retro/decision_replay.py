"""Read-only replay of recorded orch.jsonl logs: the frozen old why and reason reading against the event cause reader.

Usage: python3 -I decision_replay.py FOLDER. Every ORCH_LOG file under FOLDER is read; nothing is written.
Each dispatch, report and ask event is read twice: by the old reading frozen in this file, and by event_cause. A difference
is printed. Each task file of a log's folder is read twice too: its Covers facts by the frozen prose regexes and by the task text readers.
Exit 1 when a difference lies on an event or a task file without the named field the new reader needs; otherwise exit 0.
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import event_cause, no_line_cites, plan_e2e, plan_rules, plan_rules_done, steps_fields, task_text, triggers
from pipeline.configuration import (
    CAUSE_DOCFIX,
    CAUSE_E1A,
    CAUSE_E1B,
    CAUSE_E1C,
    CAUSE_E1D,
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ESCALATION_GATE,
    CAUSE_JOB_CHECK,
    CAUSE_OTHER,
    CAUSE_PREFLIGHT,
    CAUSE_PREREVIEW,
    CAUSE_QUALITY_RUN,
    CAUSE_RESEARCH_APPLY,
    CAUSE_ROUTE,
    CAUSE_SCOPE,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    CAUSE_VERIFY,
    CODE_OTHER,
    DRYRUN_FIELD,
    E2E_DONE_RE,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_CAUSE_KEY,
    EVENT_EXTRA_ROUND_KEY,
    EVENT_KIND_KEY,
    EVENT_KNOWN_KEY,
    EVENT_REASON_CODE_KEY,
    LINE_CITE_ASK_RE,
    MOCK_WORD_RE,
    ORCH_LOG,
    OUTPUTS_FIELD,
    PER_FILE_PHRASES,
    SUBPROCESS_TASK_RE,
    TOOL_FIELD,
)
from pipeline.task_text import task_ids
from pipeline.util import read_text

# The old reading, frozen: the why and reason texts as the logs recorded them before the cause fields. Literal on purpose,
# so an edit of the configuration words cannot move the old side of the comparison.
OLD_E1_WHY_CAUSE = (
    ("E1(a)", CAUSE_E1A),
    ("E1(b)", CAUSE_E1B),
    ("E1(c)", CAUSE_E1C),
    ("E1(d)", CAUSE_E1D),
)
OLD_E1_LETTER_RE = re.compile(r"E1\([a-d]\)")
OLD_ROUTE_PREFIX = "route:"
OLD_ENV_REPAIR_WHY = "environment repair (worktree_setup rerun in the job worktree)"
OLD_ENV_TEST_SUFFIX = "test run"
OLD_EXTRA_ROUND_WHY = "extra review round: the dev reworks the verbatim text of every failed review"
OLD_SCRIPT_WHY_CAUSE = (
    ("test run", CAUSE_TEST_RUN),
    ("quality run", CAUSE_QUALITY_RUN),
    ("task gates", CAUSE_TASK_GATES),
    ("escalation gate", CAUSE_ESCALATION_GATE),
    ("report preflight: the dev report checked against the task's Done line by script; FAIL goes back to the dev", CAUSE_PREFLIGHT),
    ("local pre-review", CAUSE_PREREVIEW),
    ("job check: the job worktree check (job_check_cmd) run by script after a dev DONE; FAIL goes back to the dev", CAUSE_JOB_CHECK),
    ("scope list: the files the job changed outside the Predicted paths, by script; the reviewer judges them, never a FAIL by itself", CAUSE_SCOPE),
    ("docfix: repeated docs-only one-line finding applied by script, then the reviewer runs again", CAUSE_DOCFIX),
    ("blocked dev checks: Test lines and gates in the job worktree; green goes to review, red goes back to the dev", CAUSE_VERIFY),
    ("research apply", CAUSE_RESEARCH_APPLY),
)
OLD_UNCLEAR_REASONS = (
    "no clear verdict",
    "no report file written",
    "reviewer FAIL without findings",
    "reviewer FAIL with only a CHECK-ERROR: the harness check did not run",
)
OLD_KILLED_RC = "rc=-"
OLD_ASK_SEPARATOR = ": "
OLD_FIX_PLAN_PREFIX = "fix-plan"
OLD_AUDIT_PREFIX = "audit-"
OLD_MERGE_PREFIX = "merge-w"
OLD_KIND_FIX_PLAN = "fix-plan"
OLD_KIND_AUDIT = "audit"
OLD_KIND_MERGE = "merge"
OLD_KIND_OTHER = "other"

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

# The old task file reading, frozen: the regexes of the prose heuristics, read without the Covers header. Module-level compiles of
# configuration words, so the old side keeps the words the logs were read with.
OLD_E2E_RE = re.compile(E2E_DONE_RE)
OLD_MOCK_RE = re.compile(MOCK_WORD_RE, re.IGNORECASE)
OLD_PER_FILE_SKIP_RE = re.compile(rf"(?i)({'|'.join(map(re.escape, (OUTPUTS_FIELD, TOOL_FIELD, DRYRUN_FIELD, 'Test')))}):")


def _text(value) -> str:
    """The text of a why or reason value; a missing value reads as the empty text."""
    return str(value or "")


def old_cause(why) -> str:
    """The cause the old reading gives a dispatch `why`."""
    text = _text(why)
    for prefix, cause in OLD_E1_WHY_CAUSE:
        if text.startswith(prefix):
            return cause
    if text.startswith(OLD_ENV_REPAIR_WHY):
        return CAUSE_ENV_REPAIR_TEST if text.endswith(OLD_ENV_TEST_SUFFIX) else CAUSE_ENV_REPAIR_GATES
    for word, cause in OLD_SCRIPT_WHY_CAUSE:
        if text.startswith(word):
            return cause
    if text.startswith(OLD_ROUTE_PREFIX) or OLD_E1_LETTER_RE.search(text):
        return CAUSE_ROUTE
    return CAUSE_OTHER


def old_extra_round(why) -> bool:
    """True when the old reading finds the extra-round marker in a dispatch `why`."""
    return OLD_EXTRA_ROUND_WHY in _text(why)


def old_logged(why) -> bool:
    """True when the old reading logs a dispatch `why` as a route: an E1 letter anywhere or the `route:` prefix."""
    text = _text(why)
    return text.startswith(OLD_ROUTE_PREFIX) or bool(OLD_E1_LETTER_RE.search(text))


def old_unclear(reason) -> bool:
    """True when the old reading counts a report reason as unclear: one of the unclear texts or the `rc=-` kill."""
    text = _text(reason)
    return text in OLD_UNCLEAR_REASONS or OLD_KILLED_RC in text


def old_ask_task(message) -> str:
    """The old reading of an ask: the text before the first ': '."""
    return _text(message).split(OLD_ASK_SEPARATOR, 1)[0]


def old_kind_of_task(task) -> str:
    """The step kind the old reading gives a task id by its prefix: fix-plan, audit or merge, else other."""
    text = _text(task)
    if text.startswith(OLD_FIX_PLAN_PREFIX):
        return OLD_KIND_FIX_PLAN
    if text.startswith(OLD_AUDIT_PREFIX):
        return OLD_KIND_AUDIT
    if text.startswith(OLD_MERGE_PREFIX):
        return OLD_KIND_MERGE
    return OLD_KIND_OTHER


def old_fix_task_ids(evs: list, task_names) -> set:
    """The fix task ids the old reading gives a log: the dev tasks dispatched from the first report of a fix-plan task on, among TASK_NAMES."""
    first = next((i for i, e in enumerate(evs) if e.get("ev") == EV_REPORT and old_kind_of_task(e.get("task")) == OLD_KIND_FIX_PLAN), None)
    if first is None:
        return set()
    return {e.get("task") for e in evs[first:] if e.get("ev") == EV_DISPATCH and e.get("role") == "dev" and e.get("task") in task_names}


def _done_values(text: str) -> list[str]:
    """The values of the Done lines of a task file text; [""] when there are none."""
    return [value for _, value in task_text.lines(text, "Done")] or [""]


def old_e2e(text: str) -> bool:
    """True when the old reading finds an e2e Done line (E2E_DONE_RE) in a task file text, header not read."""
    return bool(OLD_E2E_RE.search(" ".join(_done_values(text))))


def old_per_file(text: str) -> bool:
    """True when the old reading finds a per-file phrase (PER_FILE_PHRASES) outside the Outputs, Tool, Dry run and Test lines."""
    body = "\n".join(ln for ln in text.splitlines() if not OLD_PER_FILE_SKIP_RE.match(ln))
    return any(re.search(p, body) for p in PER_FILE_PHRASES)


def old_no_line_cites(text: str) -> bool:
    """True when the old reading finds a no-line-cites ask (LINE_CITE_ASK_RE) in one Done line of a task file text."""
    return any(LINE_CITE_ASK_RE.search(value) for value in _done_values(text))


def old_mock(text: str) -> bool:
    """True when the old reading finds a mock word (MOCK_WORD_RE) in a Goal or Done line of a task file text."""
    return bool(OLD_MOCK_RE.search(" ".join(value for _, value in task_text.lines(text, "Goal", "Done"))))


def old_subprocess(text: str) -> bool:
    """True when the old reading finds a subprocess Test or Goal line (SUBPROCESS_TASK_RE) in a task file text."""
    return bool(re.search(SUBPROCESS_TASK_RE, text))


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
    e2e_task=task_text.e2e_task,
    is_per_file_task=plan_rules.is_per_file_task,
    asks_no_line_cites=no_line_cites.asks_no_line_cites,
    says_mock=plan_e2e.says_mock,
    says_subprocess=plan_rules_done.says_subprocess,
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


def _task_checks(folder: str, reader) -> list[tuple[str, str, object, object, bool]]:
    """(task file path, check, old value, new value, has the named field) for each task file of FOLDER. The field is the Covers header: a file without a valid one has no field."""
    out: list[tuple[str, str, object, object, bool]] = []
    for name in task_ids(folder):
        path = os.path.join(folder, name + ".md")
        text = read_text(path)
        has_header = task_text.covers(text) is not None
        new_line_cites = any(reader.asks_no_line_cites(text, value) for value in _done_values(text))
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
            for check, old, new, has_field in _checks(e, reader, kinds):
                if old != new:
                    result.differences.append(Difference(path, number, check, old, new, has_field))
        for check, old, new, has_field in _log_checks(path, evs, reader):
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
