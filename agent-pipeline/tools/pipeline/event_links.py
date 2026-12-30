"""Event links of orch.jsonl: a dispatch event names the report it reacts to (its `answers` field), and the readers pair events by that id.

A report event carries the id of its dispatch, so an `answers` id names a report and that report's dispatch names the
report before it. The readers read the field first; the old position reading is the fallback for a link without a usable key.
This module imports only the configuration package and event_cause.
"""

from . import event_cause
from .configuration import (
    CAUSE_ESCALATION_GATE,
    DEV,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EVENT_ANSWERS_KEY,
    FAIL,
    REVIEWER,
)


def answers_of(e):
    """The report ids a dispatch event reacts to: a tuple for a str (empty for '') or a list of str; None when the key is absent or another type."""
    field = e.get(EVENT_ANSWERS_KEY)
    if isinstance(field, str):
        return (field,) if field else ()
    if isinstance(field, list) and all(isinstance(x, str) for x in field):
        return tuple(field)
    return None


def _dispatch_by_id(full) -> dict:
    """The dispatch events of the log by id (a later event with the same id wins)."""
    return {e["id"]: e for e in full if e["ev"] == EV_DISPATCH and "id" in e}


def _report_by_id(full) -> dict:
    """The report events of the log by id (a later event with the same id wins)."""
    return {e["id"]: e for e in full if e["ev"] == EV_REPORT and "id" in e}


def _dispatch_of(full, report) -> dict | None:
    """The dispatch event of a report event: the event with the same id."""
    return _dispatch_by_id(full).get(report.get("id"))


def reacts_to(full, disp, report_id) -> bool | None:
    """True when the chain of answers from dispatch `disp` reaches `report_id`; False when the chain ends ('', an unknown id or a
    repeated id); None when a link of the chain has no usable key, or is a report recorded with no dispatch (a `retry` record, a
    blocked rebase), so the chain cannot be followed past it."""
    dispatches, reports = _dispatch_by_id(full), _report_by_id(full)
    seen: set[str] = set()
    unusable = False
    todo = [disp]
    while todo:
        cur = todo.pop(0)
        ids = answers_of(cur) if cur is not None else None
        if ids is None:
            unusable = True
            continue
        for rid in ids:
            if rid == report_id:
                return True
            if rid in seen:
                continue
            seen.add(rid)
            if rid in dispatches:
                todo.append(dispatches[rid])
            elif rid in reports:
                unusable = True
    return None if unusable else False


def _walk_back(full, start, want):
    """The nearest report along the answers chain from dispatch `start` that `want` accepts, as (report, True); (None, True) when
    the chain ends without one; (None, False) when a link has no usable key."""
    reports = _report_by_id(full)
    dispatches = _dispatch_by_id(full)
    if start is None:
        return None, False
    seen: set[str] = set()
    todo = [start]
    while todo:
        cur = todo.pop(0)
        ids = answers_of(cur)
        if ids is None:
            return None, False
        for rid in ids:
            if rid in seen:
                continue
            seen.add(rid)
            r = reports.get(rid)
            if r is not None and want(r):
                return r, True
            if rid in dispatches:
                todo.append(dispatches[rid])
    return None, True


def _index_of(evs, e) -> int:
    """The position of event `e` in `evs` by its kind and id; -1 when it is not there."""
    for i, x in enumerate(evs):
        if x.get("ev") == e.get("ev") and x.get("id") == e.get("id"):
            return i
    return -1


def _is_reviewer_report(r) -> bool:
    """True for a report event of the reviewer role."""
    return r["ev"] == EV_REPORT and r.get("role") == REVIEWER


def _is_fail_reviewer(r) -> bool:
    """True for a reviewer report with a FAIL or ESCALATE verdict."""
    return _is_reviewer_report(r) and r.get("verdict") in (FAIL, ESCALATE)


def _fail_or_none(r):
    """The reviewer report `r` when it is a FAIL or ESCALATE one; None for a PASS, another role or no report."""
    return r if r is not None and _is_fail_reviewer(r) else None


def reviewer_before(full, mine, dev_report):
    """The reviewer report a dev report reacts to, returned only when its verdict is FAIL or ESCALATE; None otherwise.
    Chain path (the dev report has a usable key): walk its answers chain and take the nearest reviewer FAIL or ESCALATE report in
    `mine`; other roles and reviewer PASS reports are walked past. Fallback (no usable key): the nearest reviewer report before
    `dev_report` in `mine`; if that one is a PASS, the result is None and older reports are not looked at."""
    mine_ids = {e.get("id") for e in mine if e["ev"] == EV_REPORT}

    def want(r):
        return r.get("id") in mine_ids and _is_fail_reviewer(r)

    found, usable = _walk_back(full, _dispatch_of(full, dev_report), want)
    if usable:
        return _fail_or_none(found)
    idx = _index_of(mine, dev_report)
    if idx < 0:
        return None
    return _fail_or_none(next((e for e in reversed(mine[:idx]) if _is_reviewer_report(e)), None))


def _after(mine, e, failure) -> bool:
    """True when event `e` stands after `failure` in `mine` (both found in `mine`)."""
    i, j = _index_of(mine, e), _index_of(mine, failure)
    return i >= 0 and j >= 0 and i > j


def gate_dispatch(full, failure):
    """The escalation gate dispatch of the failure's task that judged `failure`, searched in the whole log `full` (the step may be planned
    without the gate events in its own list): first one whose answers chain reaches `failure`, else one that stands after `failure`. A gate dispatched later
    judged it, because `failure` is still the task's latest; its chain can end short of it (a script report or a retry report in between).
    None when there is none."""
    gates = [g for g in full if g["ev"] == EV_DISPATCH and g.get("task") == failure.get("task") and event_cause.cause(g) == CAUSE_ESCALATION_GATE]
    keyed = next((g for g in gates if reacts_to(full, g, failure.get("id")) is True), None)
    return keyed or next((g for g in gates if _after(full, g, failure)), None)


def ran_for(full, mine, report, cause) -> bool:
    """True when a dispatch of cause `cause` in `mine` reacts to `report`, or stands after it in `mine`. The answers chain alone misses a report
    logged while an earlier check was in flight: the next check answers that check's report, so no later chain ever reaches `report`."""
    for g in mine:
        if g["ev"] != EV_DISPATCH or event_cause.cause(g) != cause:
            continue
        if _after(mine, g, report) or reacts_to(full, g, report.get("id")) is True:
            return True
    return False


def dispatch_links(evs, d) -> dict:
    """The answers field of a dispatch about to be logged: for a late merge batch (d['tasks']) the list of each covered task's last
    dev DONE report id (tasks with none left out); otherwise the id of the latest report of d['task'] that its dispatch does not
    record as an escalation gate, '' when there is none."""
    if d.get("tasks"):
        ids = []
        for t in d["tasks"]:
            done = next((e for e in reversed(evs) if e["ev"] == EV_REPORT and e.get("task") == t and e.get("role") == DEV and e.get("verdict") == DONE), None)
            if done is not None:
                ids.append(done["id"])
        return {EVENT_ANSWERS_KEY: ids}
    disps = _dispatch_by_id(evs)
    for e in reversed(evs):
        if e["ev"] != EV_REPORT or e.get("task") != d["task"]:
            continue
        disp = disps.get(e.get("id"))
        if disp is not None and event_cause.cause(disp) == CAUSE_ESCALATION_GATE:
            continue
        return {EVENT_ANSWERS_KEY: e["id"]}
    return {EVENT_ANSWERS_KEY: ""}


def batch_covered(evs, i, done_index) -> bool:
    """True when the late merge batch evs[i] covers the report evs[done_index]: its list in `answers` holds the report id; without a
    list, the position reading (the report stands before the batch). A report with no id, or no report (done_index < 0), is not covered."""
    if done_index < 0:
        return False
    rid = evs[done_index].get("id")
    if not rid:
        return False
    if isinstance(evs[i].get(EVENT_ANSWERS_KEY), list):
        ids = answers_of(evs[i])
        if ids is not None:
            return rid in ids
    return done_index < i
