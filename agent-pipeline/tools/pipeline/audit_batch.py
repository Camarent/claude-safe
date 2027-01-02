"""The combined audit of a small stage (audit_shape): one arch audit with the sec checklist in its prompt, in place of audit-sec and audit-arch."""

import os

from .configuration import DEFAULT_AGENTS_DIR, ENV_AGENTS_DIR, EV_DISPATCH
from .configuration.status_marks import FINDING_AREA_SECURITY

COMBINED_FLAG = "combined_audit"  # key in the audit flags: True when the stage runs the combined audit
ARCH_AGENT = "arch-auditor"
SEC_AGENT = "sec-auditor"


def covers_security(role: str, evs: list[dict]) -> bool:
    """-> True for the sec audit, and for the arch audit of a stage whose log EVS dispatched no sec-auditor (the combined small-batch audit)."""
    return role == SEC_AGENT or (role == ARCH_AGENT and not any(e.get("ev") == EV_DISPATCH and e.get("role") == SEC_AGENT for e in evs))


def combined_clause(flags, ag) -> str:
    """-> the prompt sentence that gives the combined arch audit the sec-auditor checklist, by naming its agent file. "" for every other audit."""
    if not flags.get(COMBINED_FLAG) or ag != ARCH_AGENT:
        return ""
    agents_dir = os.environ.get(ENV_AGENTS_DIR) or DEFAULT_AGENTS_DIR
    name = SEC_AGENT + ".md"
    agent_file = os.path.join(agents_dir, name) if agents_dir else name  # no agents dir known: name the file only
    return f' This stage is a small batch: this one audit covers security too. Read {agent_file} (the sec-auditor agent file) and apply its Check list to the stage changes, nothing else of that file. Never print secrets or personal data: cite file:line and the kind only. Report security findings like any other finding, each with `"area": "{FINDING_AREA_SECURITY}"` in its `findings` entry: one of those opens a fix round also when it is risky.'
