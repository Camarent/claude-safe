"""A check that its turn cap stopped: a session that reached the warning of its cap and lists parts under `unchecked`, or one that was cut with no report.
Neither may count as passed. A session below the warning had turns left, so its list is kept in the report event as information and changes no verdict.

The examiner has its own list of unchecked scenarios (examiner.judge), so its reports are left alone here."""

import re

from .audit_intake import audit_report_name
from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, AUDITORS, BLOCKED, CLEAN, ESCALATE, PASS, REVIEWER, VERDICT_PREFIX
from .configuration.entry_flow import UNCHECKED_KEY
from .configuration.turn_limits import EV_TURN_LIMIT, UNFINISHED_KEY
from .configuration.verdicts import EXAMINER
from .util import read_text, work_path
from .verdicts import unchecked_of

_LATER_PASS_RE = re.compile(rf"(?:-\d+|{re.escape(AUDIT_ESCALATE_SUFFIX)})$")  # a re-audit or the Opus rerun: neither may escalate


def left_verdict(role: str, step: str) -> str:
    """-> the verdict of ROLE in STEP when a part of its work is left: ESCALATE where a stronger model follows, else BLOCKED, which asks the lead."""
    if role == REVIEWER or (role in AUDITOR_ESCALATE and not _LATER_PASS_RE.search(step)):
        return ESCALATE
    return BLOCKED


def with_left(stage_dir: str, d: dict, body: str, taken: tuple[str, str, dict], evs: list[dict]) -> tuple[str, str, dict]:
    """-> TAKEN (verdict, reason, report event fields) of the report BODY of dispatch D, with what it names as not checked in the fields. When the stage log
    EVS says that the session reached its turn limit, a CLEAN or PASS with such a list becomes the left_verdict. An auditor's report file counts too, as its
    reply may be a summary; the Opus rerun shares the file of the first pass, so there only the reply counts."""
    role, step = d["role"], d.get("task") or ""
    if role == EXAMINER or (role != REVIEWER and role not in AUDITORS):
        return taken
    name = "" if role == REVIEWER or step.endswith(AUDIT_ESCALATE_SUFFIX) else audit_report_name(step)
    left = unchecked_of(body) or (unchecked_of(read_text(work_path(stage_dir, name))) if name else [])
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


def cut_report(role: str, step: str, used: dict) -> str:
    """-> the report text of a session of ROLE in STEP that ended with no report, from its usage USED. A first sec or arch pass cut at its turn cap goes to the
    Opus rerun with its higher cap; a second run under the same cap would end the same way."""
    if used.get("cap_hit") and role in AUDITOR_ESCALATE and left_verdict(role, step) == ESCALATE:
        return f"{VERDICT_PREFIX}{ESCALATE}\nNothing was reported: the session was cut at its cap of {used.get('turn_cap', 0)} turns and left no report\n"
    return used["result"]
