"""E1 dispatch gate: decides when a dev or reviewer runs on Sonnet, from the task's own events.

E1 events (`mine` = the task's events, the same list the task state reads):
  a  dev: the gate stayed red after the Haiku tries (red test/gate reports, or failed review rounds)
  b  dev: the last dev report is ESCALATE (a missing-harness reason stays on Haiku, see is_missing_harness), or an earlier E1 dev dispatch keeps the task on Sonnet
  c  reviewer: a reviewer ESCALATE report exists; later reviewers stay on Sonnet
  d  fix-gate dev (role `fix-gate`, `mine` = the earlier fix-gate steps of the wave): an earlier fix dev ended BLOCKED or its re-merge FAILed
No event means Haiku. This module imports nothing from steps: steps imports it.
"""

import re

from .configuration import (
    BLOCKED,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EXACT_FIX_LINE,
    FAIL,
    HAIKU_DEV_TRIES,
    HAIKU_REWORK_TRIES,
    MISSING_HARNESS_PHRASES,
    MODEL_HAIKU,
    MODEL_SONNET,
    PLAN_ERROR,
    SPEC_CONFLICT,
)
from .providers import claude_row, route
from .steps_fields import escalate_reason
from .util import read_text

E1_WHY = {
    "a": "E1(a): dev gate stayed red after the Haiku tries; Sonnet dev",
    "b": "E1(b): dev escalated; Sonnet dev",
    "c": "E1(c): reviewer escalated; Sonnet reviewer",
    "d": "E1(d): fix-gate fix failed (BLOCKED or red re-merge); Sonnet fix",
}
PLAN_ERROR_RE = re.compile(rf"^\s*{PLAN_ERROR}:\s*(.*)$", re.MULTILINE)  # reviewer report line: the task file is wrong, not the dev
SPEC_CONFLICT_RE = re.compile(rf"^\s*{SPEC_CONFLICT}:\s*(.*)$", re.MULTILINE)  # reviewer report line: the Done line contradicts the plan; the lead is asked
EXACT_FIX_RE = re.compile(EXACT_FIX_LINE, re.MULTILINE)


def is_exact_fix(report):
    """True when reviewer FAIL report REPORT carries a one-line exact fix (`EXACT-FIX: <file>:<line> <text>`), the gate for the extra Sonnet round."""
    return bool(EXACT_FIX_RE.search(read_text(report.get("file") or "")))


def _script_ids(mine, word):
    """Ids of this task's script dispatches whose `why` starts with `word` (test run, task gates)."""
    return {e["id"] for e in mine if e["ev"] == EV_DISPATCH and e.get("role") == "script" and (e.get("why") or "").startswith(word)}


def _sonnet_ids(mine, role):
    return {e["id"] for e in mine if e["ev"] == EV_DISPATCH and e["role"] == role and e["model"] == MODEL_SONNET}


def _is_plan_error(report):
    """True when reviewer FAIL report REPORT carries a `PLAN-ERROR:` line (the task file is wrong, no dev round)."""
    return bool(PLAN_ERROR_RE.search(read_text(report.get("file") or "")))


def _is_spec_conflict(report):
    """True when reviewer FAIL report REPORT carries a `SPEC-CONFLICT:` line (the lead is asked, no dev round)."""
    return bool(SPEC_CONFLICT_RE.search(read_text(report.get("file") or "")))


def _failed_review_rounds(mine):
    """Reviewer FAILs that are no PLAN-ERROR or SPEC-CONFLICT, plus ESCALATEs of Sonnet reviewers (nobody stronger is left)."""
    sonnet = _sonnet_ids(mine, "reviewer")
    return sum(
        1
        for e in mine
        if e["ev"] == EV_REPORT
        and e["role"] == "reviewer"
        and ((e["verdict"] == FAIL and not _is_plan_error(e) and not _is_spec_conflict(e)) or (e["verdict"] == ESCALATE and e["id"] in sonnet))
    )


def _red_gate_reports(mine):
    """Red FAIL reports of the test run and the task gates."""
    ids = _script_ids(mine, "test run") | _script_ids(mine, "task gates")
    return sum(1 for e in mine if e["ev"] == EV_REPORT and e["verdict"] == FAIL and e["id"] in ids)


def missing_harness_escalate(report) -> str | None:
    """-> the ESCALATE reason of dev report REPORT when it names a missing harness or fixture (MISSING_HARNESS_PHRASES, whole words), else None.

    The one per-task signal for that reason: the dispatch path reads it via is_missing_harness (one Haiku retry, then a plan gap for the lead, no Sonnet).
    """
    reason = escalate_reason(read_text(report.get("file") or "")).lower()
    if any(re.search(rf"\b{re.escape(phrase)}\b", reason) for phrase in MISSING_HARNESS_PHRASES):
        return reason
    return None


def is_missing_harness(report) -> bool:
    """True when dev ESCALATE report REPORT names a missing harness or fixture (see missing_harness_escalate)."""
    return missing_harness_escalate(report) is not None


def _last_dev_escalates(mine):
    """The last dev report of the task is an ESCALATE whose reason is no missing harness (that one gets a Haiku retry, then a plan gap)."""
    dev_reports = [e for e in mine if e["ev"] == EV_REPORT and e["role"] == "dev"]
    return bool(dev_reports) and dev_reports[-1]["verdict"] == ESCALATE and not is_missing_harness(dev_reports[-1])


def _sonnet_e1_dispatched(mine):
    """A Sonnet dev was dispatched for an E1 route: the route is sticky."""
    return any(e["ev"] == EV_DISPATCH and e["role"] == "dev" and e["model"] == MODEL_SONNET and (e.get("why") or "").startswith("E1(") for e in mine)


def _dev_event(mine):
    if _red_gate_reports(mine) >= HAIKU_DEV_TRIES or _failed_review_rounds(mine) > HAIKU_REWORK_TRIES:
        return "a"
    return "b" if _last_dev_escalates(mine) or _sonnet_e1_dispatched(mine) else None


def _reviewer_event(mine):
    escalated = any(e["ev"] == EV_REPORT and e["role"] == "reviewer" and e["verdict"] == ESCALATE for e in mine)
    return "c" if escalated else None


def _fix_gate_event(mine):
    """E1(d): an earlier fix-gate dev of this wave ended BLOCKED, or its re-merge script step FAILed (the red gate is still there)."""
    return (
        "d"
        if any(e["ev"] == EV_REPORT and ((e["role"] == "dev" and e["verdict"] == BLOCKED) or (e["role"] == "script" and e["verdict"] == FAIL)) for e in mine)
        else None
    )


def e1_event(role, mine) -> str | None:
    """-> 'a', 'b', 'c', 'd' or None: the E1 event that holds for ROLE ('dev', 'reviewer' or 'fix-gate') in the task's events MINE."""
    if role == "dev":
        return _dev_event(mine)
    if role == "reviewer":
        return _reviewer_event(mine)
    if role == "fix-gate":
        return _fix_gate_event(mine)
    return None


def provider_for(role, tier, mine):
    """-> the route row (providers.route) that ROLE at TIER runs on; the claude row while an E1 event holds (a Sonnet E1 dispatch stays on claude)."""
    if e1_event(role, mine) is not None:
        return claude_row(role, tier)
    return route(role, tier)


def model_for(role, task, mine) -> tuple[str, str | None]:
    """-> (model, why): Sonnet with an `E1(...)` why when an E1 event holds for ROLE, else (Haiku, None).

    TASK is not read: the owner_sonnet and review_sonnet flags no longer pick a model. For role `fix-gate` TASK is None.
    """
    event = e1_event(role, mine)
    if event is None:
        return MODEL_HAIKU, None
    return MODEL_SONNET, E1_WHY[event]
