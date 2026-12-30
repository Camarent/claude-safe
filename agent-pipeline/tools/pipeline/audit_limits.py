"""What ends an auditor session: a cost budget, and a turn cap for a project that still sets one. 0 = no limit."""

from .configuration import AUDIT_ESCALATE_SUFFIX
from .configuration.entry_flow import AUDITOR_BUDGET_KEY, AUDITOR_ESCALATE_BUDGET_KEY


def auditor_limits(cfg: dict, step: str | None) -> tuple[int, float]:
    """-> (most turns, most USD) of the session of audit STEP; the Opus rerun after an ESCALATE has its own, larger limits."""
    if (step or "").endswith(AUDIT_ESCALATE_SUFFIX):
        return cfg["auditor_escalate_max_turns"], cfg[AUDITOR_ESCALATE_BUDGET_KEY]
    return cfg["auditor_max_turns"], cfg[AUDITOR_BUDGET_KEY]
