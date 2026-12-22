"""Read-only replay of recorded orch.jsonl logs: the frozen old why and reason reading against the event cause reader.

Usage: python3 -I decision_replay.py FOLDER. Every ORCH_LOG file under FOLDER is read; nothing is written.
Each dispatch, report and ask event is read twice: by the old reading frozen in this file, and by event_cause. A difference
is printed. Exit 1 when a difference lies on an event without the named field the new reader needs; otherwise exit 0.
"""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import event_cause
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
    EV_DISPATCH,
    EV_REPORT,
    EVENT_CAUSE_KEY,
    EVENT_EXTRA_ROUND_KEY,
    EVENT_REASON_CODE_KEY,
    ORCH_LOG,
)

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

CHECK_CAUSE = "cause"
CHECK_EXTRA_ROUND = "extra_round"
CHECK_LOGGED = "logged"
CHECK_UNCLEAR = "unclear"
CHECK_ASK_TASK = "ask_task"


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


def _checks(e: dict, reader) -> list[tuple[str, object, object, bool]]:
    """(check, old value, new value, has the named field) for one event. The reader is event_cause or a stand-in with its functions."""
    ev = e.get("ev")
    if ev == EV_DISPATCH:
        why = e.get("why")
        has_cause = EVENT_CAUSE_KEY in e
        has_round = EVENT_EXTRA_ROUND_KEY in e
        return [
            (CHECK_CAUSE, old_cause(why), reader.cause(e), has_cause),
            (CHECK_EXTRA_ROUND, old_extra_round(why), reader.extra_round(e), has_round),
            (CHECK_LOGGED, old_logged(why), reader.route_logged(e), has_cause),
        ]
    if ev == EV_REPORT:
        return [(CHECK_UNCLEAR, old_unclear(e.get("reason")), reader.reason_code(e) != CODE_OTHER, EVENT_REASON_CODE_KEY in e)]
    if ev == event_cause.EV_ASK:
        return [(CHECK_ASK_TASK, old_ask_task(e.get("message")), reader.ask_task(e), False)]
    return []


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


def replay(root: str, reader=event_cause) -> Replay:
    """Compare the old reading with `reader` over every log under root. Nothing is written."""
    result = Replay()
    for path in find_logs(root):
        result.logs += 1
        for number, e in _read_events(path, result):
            result.events += 1
            for check, old, new, has_field in _checks(e, reader):
                if old != new:
                    result.differences.append(Difference(path, number, check, old, new, has_field))
    return result


def _report_line(d: Difference) -> str:
    """One printed line for a difference."""
    return f"{d.path}:{d.line}: {d.check}: old {d.old!r} new {d.new!r}"


def main(argv=None, reader=event_cause) -> int:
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
