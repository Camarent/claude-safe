"""A session that ended before its work was done. First a check that its turn cap stopped: a session
that reached the warning of its cap and lists parts under `unchecked`, or one that was cut with no report.
Neither may count as passed. A session below the warning had turns left, so its list is kept in the report event as information and changes no verdict.

The examiner has its own list of unchecked scenarios (examiner.judge), so its reports are left alone here."""

import os
import re

from . import gitx
from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, AUDITORS, BLOCKED, CLEAN, ESCALATE, PASS, REVIEWER, VERDICT_PREFIX
from .configuration.entry_flow import UNCHECKED_KEY
from .configuration.step_texts import NO_REPORT_TEXT, NO_TURN_REPORT
from .configuration.turn_limits import EV_TURN_LIMIT, FILE_CLOCK_SLACK_S, UNFINISHED_KEY
from .configuration.verdicts import EXAMINER
from .util import read_text
from .verdicts import has_bold_verdict_line, unchecked_of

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


def _own_report(u: dict, report: str) -> str:
    """-> the text of the file REPORT when the session of usage U wrote it: it is not older than the start of its last attempt, which found none there
    (report_input.start_clean). "" for another one, and for a session that never started."""
    started = u.get("started") or 0
    if not started or not os.path.isfile(report) or os.path.getmtime(report) < started - FILE_CLOCK_SLACK_S:
        return ""
    return read_text(report)


def _committed(u: dict, cwd: str) -> bool:
    """-> True when the newest commit of the job worktree CWD was made in the session of usage U."""
    made = gitx.try_text(cwd, "log", "-1", "--format=%ct").strip() if cwd and u.get("started") else ""
    return made.isdigit() and int(made) >= u["started"] - FILE_CLOCK_SLACK_S


def lost_text(u: dict, report: str, cwd: str, why: str) -> str:
    """-> the report the driver writes in the place of the file REPORT for a session of usage U that gave no result of its own, "" when the session decides.

    A count of 0 turns proves nothing: a session that was ended has no count when its transcript or export is missing. So what it left decides. A report with a
    verdict that it wrote itself stands. Other work, a commit in its job worktree CWD ("" for a role without one) or a report with no verdict, makes it a
    session that ended with no report. With nothing of this, no model turn ran. WHY: the reason it ended. A BLOCKED the pipeline wrote itself (a review
    that could not start) keeps its own."""
    if u.get("turns") != 0 or str(u.get("result") or "").startswith(f"{VERDICT_PREFIX}{BLOCKED}"):
        return ""
    own = _own_report(u, report)
    if has_bold_verdict_line(own):
        return ""
    return (NO_REPORT_TEXT if own.strip() or _committed(u, cwd) else NO_TURN_REPORT).format(why=why)


def cut_report(role: str, step: str, used: dict) -> str:
    """-> the report text of a session of ROLE in STEP that ended with no report, from its usage USED. A first sec or arch pass cut at its turn cap goes to the
    Opus rerun with its higher cap; a second run under the same cap would end the same way."""
    if used.get("cap_hit") and role in AUDITOR_ESCALATE and left_verdict(role, step) == ESCALATE:
        return f"{VERDICT_PREFIX}{ESCALATE}\nNothing was reported: the session was cut at its cap of {used.get('turn_cap', 0)} turns and left no report\n"
    return used["result"]
