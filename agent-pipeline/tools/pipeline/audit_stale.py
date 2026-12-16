"""Stale audit reports: which BAD audits name an older stage head than the stage branch now (the fix plan needs a current report)."""

import os

from . import gitx
from .audit_format import _header_sha, _wb
from .configuration import EV_RETRY, WORK_DIR

STALE_AUDIT_KEY = "stale_audit"  # retry event key: the driver re-runs an audit whose report named an older stage head


def stale_audit_keys(a, cfg, evs, bad, suffix) -> list[str]:
    """-> the audit keys of BAD (step ids `k + suffix`) whose report names an older head than the stage branch now, or none; an audit already re-run for this stale report is not listed again."""
    head = gitx.try_text(a.dir, "rev-parse", "--verify", "-q", f"{_wb(a, cfg)}^{{commit}}").strip()
    if not head:
        return []
    out = []
    for k, _ in bad:
        if any(e["ev"] == EV_RETRY and e.get("task") == k + suffix and e.get(STALE_AUDIT_KEY) for e in evs):
            continue
        rep = os.path.join(a.dir, WORK_DIR, a.stage, "audits", f"{k}{suffix}.md")
        sha = _header_sha(rep) if os.path.isfile(rep) else ""
        if not sha or not head.startswith(sha):
            out.append(k)
    return out
