"""What ends an auditor session: a cost budget, and a turn cap for a project that still sets one. 0 = no limit. The brief names the budget, and a session
that reached it is not run again with the same one."""

import re

from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, BLOCKED, ESCALATE, SESSION_END_BUDGET, VERDICT_PREFIX
from .configuration.entry_flow import AUDITOR_BUDGET_KEY, AUDITOR_ESCALATE_BUDGET_KEY

_LATER_PASS_RE = re.compile(rf"(?:-\d+|{re.escape(AUDIT_ESCALATE_SUFFIX)})$")  # a re-audit or the Opus rerun: neither may escalate


def auditor_limits(cfg: dict, step: str | None) -> tuple[int, float]:
    """-> (most turns, most USD) of the session of audit STEP; the Opus rerun after an ESCALATE has its own, larger limits."""
    if (step or "").endswith(AUDIT_ESCALATE_SUFFIX):
        return cfg["auditor_escalate_max_turns"], cfg[AUDITOR_ESCALATE_BUDGET_KEY]
    return cfg["auditor_max_turns"], cfg[AUDITOR_BUDGET_KEY]


def _budget_text(usd: float) -> str:
    return f" Your session has a cost budget of {usd} USD and is cut without a warning when it is used up."


def audit_budget_clause(cfg: dict, escalates: bool, rerun: bool = False) -> str:
    """-> the audit brief text on the budget, "" without one. ESCALATES: this pass may answer ESCALATE. RERUN: the Opus rerun, with its larger budget."""
    usd = cfg.get(AUDITOR_ESCALATE_BUDGET_KEY if rerun else AUDITOR_BUDGET_KEY) or 0
    if not usd:
        return ""
    end = f"answer {ESCALATE} and name them" if escalates else f"answer {BLOCKED} and name them"
    return (
        _budget_text(usd) + " Write the report file after the first area and complete it as you go, with every area you did not reach marked UNKNOWN. "
        f"Stop in time to reply; when areas are left then, {end}."
    )


def exam_budget_clause(cfg: dict) -> str:
    """-> the examiner brief text on the budget, "" without one."""
    usd = cfg.get(AUDITOR_BUDGET_KEY) or 0
    if not usd:
        return ""
    return _budget_text(usd) + (
        " A cut session leaves no report: run the entry's own case first, and reply in time with what you have, the rest named as not checked."
    )


def budget_report(step: str, role: str, usd: float) -> str:
    """-> the report text of audit STEP of ROLE whose session was cut at its budget of USD. A first pass that has an Opus rerun escalates to it (a larger
    budget); any other step is BLOCKED for the lead. Neither is run again with the same budget."""
    rerun = role in AUDITOR_ESCALATE and not _LATER_PASS_RE.search(step)
    why = f"{SESSION_END_BUDGET.format(usd)} used up: the audit is not finished, every area its report file does not name is UNKNOWN"
    return f"{VERDICT_PREFIX}{ESCALATE if rerun else BLOCKED}\n{why}\n"
