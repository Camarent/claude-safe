"""A check that was not finished: a report with a `NOT CHECKED:` line, or a session cut at its turn cap. Neither may count as passed.

The examiner has its own list of unchecked scenarios (examiner.judge), so its reports are left alone here."""

import re

from .audit_intake import audit_report_name
from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, AUDITORS, BLOCKED, CLEAN, ESCALATE, PASS, REVIEWER, VERDICT_PREFIX
from .configuration.turn_limits import LEFT_LINE_MARK
from .configuration.verdicts import EXAMINER
from .util import read_text, work_path
from .verdicts import names_left

_LATER_PASS_RE = re.compile(rf"(?:-\d+|{re.escape(AUDIT_ESCALATE_SUFFIX)})$")  # a re-audit or the Opus rerun: neither may escalate


def left_verdict(role: str, step: str) -> str:
    """-> the verdict of ROLE in STEP when a part of its work is left: ESCALATE where a stronger model follows, else BLOCKED, which asks the lead."""
    if role == REVIEWER or (role in AUDITOR_ESCALATE and not _LATER_PASS_RE.search(step)):
        return ESCALATE
    return BLOCKED


def with_left(stage_dir: str, d: dict, body: str, result: tuple[str, str]) -> tuple[str, str]:
    """-> RESULT (verdict, reason) of the report BODY of dispatch D, or its left_verdict when it says CLEAN or PASS and still names something not checked. An
    auditor's report file counts too, as its reply may be a summary; the Opus rerun shares the file of the first pass, so there only the reply counts."""
    role, step = d["role"], d.get("task") or ""
    if result[0] not in (CLEAN, PASS) or role == EXAMINER or (role != REVIEWER and role not in AUDITORS):
        return result
    name = "" if role == REVIEWER or step.endswith(AUDIT_ESCALATE_SUFFIX) else audit_report_name(step)
    left = names_left(body) or (names_left(read_text(work_path(stage_dir, name))) if name else "")
    return (left_verdict(role, step), f"{result[0]} with work left, not checked: {left}") if left else result


def cut_report(role: str, step: str, used: dict) -> str:
    """-> the report text of a session of ROLE in STEP that ended with no report, from its usage USED. A first sec or arch pass cut at its turn cap goes to the
    Opus rerun with its higher cap; a second run under the same cap would end the same way."""
    if used.get("cap_hit") and role in AUDITOR_ESCALATE and left_verdict(role, step) == ESCALATE:
        return f"{VERDICT_PREFIX}{ESCALATE}\n{LEFT_LINE_MARK}: the session was cut at its cap of {used.get('turn_cap', 0)} turns and left no report\n"
    return used["result"]
