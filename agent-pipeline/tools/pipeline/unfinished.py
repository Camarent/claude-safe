"""A check that its turn cap stopped: a session that reached the warning of its cap and lists parts under `unchecked`, or one that was cut with no report.
Neither may count as passed. A session below the warning had turns left, so its list is kept in the report event as information and changes no verdict.

The examiner has its own list of unchecked scenarios (examiner.judge), so its reports are left alone here."""

import re

from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, AUDITORS, BLOCKED, CLEAN, ESCALATE, PASS, REVIEWER, VERDICT_PREFIX
from .configuration.entry_flow import UNCHECKED_KEY
from .configuration.turn_limits import EV_TURN_LIMIT, UNFINISHED_KEY
from .configuration.verdicts import EXAMINER
from .verdicts import unchecked_of

_LATER_PASS_RE = re.compile(rf"(?:-\d+|{re.escape(AUDIT_ESCALATE_SUFFIX)})$")  # a re-audit or the Opus rerun: neither may escalate


def left_verdict(role: str, step: str) -> str:
    """-> the verdict of ROLE in STEP when a part of its work is left: ESCALATE where a stronger model follows, else BLOCKED, which asks the lead."""
    if role == REVIEWER or (role in AUDITOR_ESCALATE and not _LATER_PASS_RE.search(step)):
        return ESCALATE
    return BLOCKED


def with_left(d: dict, body: str, taken: tuple[str, str, dict], evs: list[dict]) -> tuple[str, str, dict]:
    """-> TAKEN (verdict, reason, report event fields) of the report BODY of dispatch D, with what it names as not checked in the fields. When the stage log
    EVS says that the session reached its turn limit, a CLEAN or PASS with such a list becomes the left_verdict."""
    role, step = d["role"], d.get("task") or ""
    if role == EXAMINER or (role != REVIEWER and role not in AUDITORS):
        return taken
    left = unchecked_of(body)
    if not left:
        return taken
    verdict, reason, fields = taken
    fields = {**fields, UNCHECKED_KEY: left}
    if not any(e["ev"] == EV_TURN_LIMIT and e.get("id") == d["id"] for e in evs):
        return verdict, reason, fields
    fields[UNFINISHED_KEY] = True
    if verdict not in (CLEAN, PASS):
        return verdict, reason, fields
    return left_verdict(role, step), f"{verdict} with work left at the turn cap, not checked: {'; '.join(left)}", fields


def never_ran(u) -> bool:
    """-> True when the session of usage U ended before the model answered once.
    A BLOCKED the pipeline wrote itself (a review that could not start) says why."""
    return u.get("turns") == 0 and not str(u.get("result") or "").startswith(f"{VERDICT_PREFIX}{BLOCKED}")


def cut_report(role: str, step: str, used: dict) -> str:
    """-> the report text of a session of ROLE in STEP that ended with no report, from its usage USED. A first sec or arch pass cut at its turn cap goes to the
    Opus rerun with its higher cap; a second run under the same cap would end the same way."""
    if used.get("cap_hit") and role in AUDITOR_ESCALATE and left_verdict(role, step) == ESCALATE:
        return f"{VERDICT_PREFIX}{ESCALATE}\nNothing was reported: the session was cut at its cap of {used.get('turn_cap', 0)} turns and left no report\n"
    return used["result"]
